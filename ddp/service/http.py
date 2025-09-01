#!/usr/bin/env python3
"""
HTTP Server Service Module

Contains the core web server functionality for WiSUN Applications.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from flask import Flask, jsonify, request

from common_executor import CommonExecutor, ExecutionMode, ProvisionMode
from service.provision_json import ProvisionRequest
from service.websocket_service import WebSocketService

# Configuration
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8080

# Shared timer file for multi-worker environments
TIMER_FILE = Path(__file__).parent.parent / 'internal_timer.timestamp'

def get_internal_timer():
    """Get the internal timer timestamp from shared file"""
    try:
        if TIMER_FILE.exists():
            with open(TIMER_FILE, 'r') as f:
                return float(f.read().strip())
    except (ValueError, FileNotFoundError, OSError):
        pass
    return None

def set_internal_timer(timestamp=None):
    """Set the internal timer timestamp in shared file"""
    if timestamp is None:
        timestamp = time.time()
    try:
        with open(TIMER_FILE, 'w') as f:
            f.write(str(timestamp))
        return timestamp
    except OSError:
        return None

class HttpServer:
    """HTTP Server management class with WebSocket support"""
    
    def __init__(self, host=None, port=None, pid_file=None, log_file=None):
        self.host = host or DEFAULT_HOST
        self.port = port or DEFAULT_PORT
        self.pid_file = pid_file or Path(__file__).parent.parent / 'server.pid'
        self.log_file = log_file or Path(__file__).parent.parent / 'server.log'
        self.internal_timer = None
        self.watchdog_thread = None
        self.shutdown_flag = False
        
        # Create Flask app
        self.app = Flask(__name__)
        
        # Initialize WebSocket service
        self.websocket_service = WebSocketService(self.app)
        
        # Initialize common executor with WebSocket service
        self.common_executor = CommonExecutor(ExecutionMode.WEB_SERVICE, self.websocket_service)
        
        self._setup_routes()
    
    def _setup_routes(self):
        """Setup Flask routes"""
        
        @self.app.route('/')
        def home():
            """Home endpoint"""
            return jsonify({
                'status': 'running',
                'message': 'WiSUN Applications Server is running',
                'pid': os.getpid()
            })

        @self.app.route('/health')
        def health():
            """Health check endpoint"""
            return jsonify({
                'status': 'healthy',
                'timestamp': time.time()
            })

        @self.app.route('/api/info')
        def info():
            """Server information endpoint"""
            return jsonify({
                'server': 'WiSUN Applications Server',
                'pid': os.getpid(),
                'host': request.host,
                'uptime': time.time() - getattr(self.app, 'start_time', time.time())
            })
        
        @self.app.route('/resetTimer', methods=['GET'])
        def reset_timer():
            """Reset the internal timer to prevent server shutdown"""
            old_timer = get_internal_timer()
            new_timer = set_internal_timer()
            print(f"[DEBUG] Worker {os.getpid()}: Timer manually reset from {old_timer} to {new_timer}")
            return jsonify({
                'status': 'timer_reset',
                'previous_timer': old_timer,
                'new_timer': new_timer,
                'time_remaining': 300 - (time.time() - new_timer) if new_timer else 0  # 5 minutes = 300 seconds
            })
        
        @self.app.route('/timerStatus', methods=['GET'])
        def timer_status():
            """Get the current timer status"""
            timer_value = get_internal_timer()
            if timer_value:
                current_time = time.time()
                elapsed_time = current_time - timer_value
                remaining_time = max(0, 300 - elapsed_time)  # 5 minutes = 300 seconds
                
                return jsonify({
                    'timer_initialized': True,
                    'worker_pid': os.getpid(),
                    'current_time': current_time,
                    'timer_start': timer_value,
                    'elapsed_seconds': elapsed_time,
                    'remaining_seconds': remaining_time,
                    'will_shutdown_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(timer_value + 300)),
                    'shutdown_flag': self.shutdown_flag
                })
            else:
                return jsonify({
                    'timer_initialized': False,
                    'worker_pid': os.getpid(),
                    'message': 'Timer not initialized yet'
                })

        @self.app.route('/api/execute', methods=['POST'])
        def execute():
                """Runs a DDP job based on the config"""
                try:
                    job_config = ProvisionRequest.from_json(request.json)
                except Exception as e:
                    return jsonify({'error': 'Invalid job config', 'message': str(e)}), 400
                
                try:
                    # Execute the provisioning job using the common executor
                    if job_config.mode == ProvisionMode.CPMS:
                        result = self.common_executor.execute(ProvisionMode.CPMS, job_config)
                    elif job_config.mode == ProvisionMode.SERCA:
                        result = self.common_executor.execute(ProvisionMode.SERCA, job_config)
                    else:
                        return jsonify({'error': 'Unknown execution mode'}), 500
                    
                    return jsonify({'status': 'success', 'result': result, 'message': 'DDP job executed successfully'})
                except Exception as e:
                    return jsonify({'error': 'Execution failed', 'message': str(e)}), 500

        @self.app.route('/api/websocket/status')
        def websocket_status():
            """Get WebSocket connection status"""
            return jsonify(self.websocket_service.get_status())
    
    def _check_server_status(self):
        """Background thread to monitor server status"""
        while not self.shutdown_flag:
            time.sleep(5)
            pid_info = self.read_pid_file()
            if pid_info and self.is_process_running(pid_info['pid']):
                # Update start time if server is running
                self.app.start_time = pid_info['start_time']
            else:
                # If server is not running, reset start time
                self.app.start_time = time.time()
    
    def _watchdog_timer(self):
        """Background thread that monitors the internal timer and shuts down server after 5 minutes of inactivity"""
        while not self.shutdown_flag:
            time.sleep(10)  # Check every 10 seconds
            
            timer_value = get_internal_timer()
            if timer_value and not self.shutdown_flag:
                current_time = time.time()
                time_elapsed = current_time - timer_value
                
                print(f"[DEBUG] Worker {os.getpid()}: Watchdog check: {time_elapsed:.1f} seconds since last timer reset")
                
                if time_elapsed >= 300:  # 5 minutes = 300 seconds
                    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Worker {os.getpid()}: Internal timer expired after 5 minutes, shutting down server...")
                    self.shutdown_flag = True
                    self.stop()
    
    def write_pid_file(self, pid):
        """Write the process ID to a file"""
        try:
            with open(self.pid_file, 'w') as f:
                json.dump({
                    'pid': pid,
                    'start_time': time.time(),
                    'host': self.host,
                    'port': self.port
                }, f)
            return True
        except Exception as e:
            print(f"Error writing PID file: {e}")
            return False

    def read_pid_file(self):
        """Read the process ID from file"""
        try:
            if self.pid_file.exists():
                with open(self.pid_file, 'r') as f:
                    return json.load(f)
        except Exception:
            pass
        return None

    def remove_pid_file(self):
        """Remove the PID file"""
        try:
            if self.pid_file.exists():
                self.pid_file.unlink()
            # Also cleanup the timer file
            if TIMER_FILE.exists():
                TIMER_FILE.unlink()
            return True
        except Exception as e:
            print(f"Error removing PID file: {e}")
            return False

    def is_process_running(self, pid):
        """Check if a process is running"""
        try:
            if sys.platform == "win32":
                # Windows
                result = subprocess.run(['tasklist', '/FI', f'PID eq {pid}'], 
                                      capture_output=True, text=True)
                return str(pid) in result.stdout
            else:
                # Unix-like systems
                os.kill(pid, 0)
                return True
        except (OSError, subprocess.SubprocessError):
            return False

    def is_port_available(self, host=None, port=None):
        """Check if a port is available for binding"""
        host = host or self.host
        port = port or self.port
        
        try:
            # First check if we can bind to the specific host:port
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((host, port))
            
            # Also check if anything is listening on 0.0.0.0:port (all interfaces)
            # which would conflict with our binding
            if host != '0.0.0.0':
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        # Try to connect to see if something is listening on all interfaces
                        sock.settimeout(1)
                        result = sock.connect_ex((host, port))
                        if result == 0:
                            # Something is listening and accepting connections
                            return False
                except:
                    pass
            
            return True
        except (socket.error, OSError):
            return False

    def find_available_port(self, start_port=None, max_attempts=10):
        """Find an available port starting from start_port"""
        start_port = start_port or self.port
        for port in range(start_port, start_port + max_attempts):
            if self.is_port_available(self.host, port):
                return port
        return None

    def get_port_usage_info(self, host=None, port=None):
        """Get information about what's using a specific port"""
        host = host or self.host
        port = port or self.port
        
        try:
            if sys.platform == "win32":
                # Windows - use netstat to find what's using the port
                result = subprocess.run(['netstat', '-ano'], capture_output=True, text=True)
                lines = result.stdout.split('\n')
                for line in lines:
                    if f':{port}' in line and 'LISTENING' in line:
                        parts = line.split()
                        if len(parts) >= 5:
                            pid = parts[-1]
                            # Try to get process name
                            try:
                                proc_result = subprocess.run(['tasklist', '/FI', f'PID eq {pid}'], 
                                                           capture_output=True, text=True)
                                proc_lines = proc_result.stdout.split('\n')
                                for proc_line in proc_lines:
                                    if pid in proc_line:
                                        proc_name = proc_line.split()[0]
                                        return f"Process: {proc_name} (PID: {pid})"
                            except:
                                pass
                            return f"PID: {pid}"
            else:
                # Unix-like systems - use lsof or netstat
                try:
                    result = subprocess.run(['lsof', '-i', f':{port}'], capture_output=True, text=True)
                    if result.stdout:
                        lines = result.stdout.strip().split('\n')
                        if len(lines) > 1:  # Skip header
                            parts = lines[1].split()
                            if len(parts) >= 2:
                                return f"Process: {parts[0]} (PID: {parts[1]})"
                except FileNotFoundError:
                    # lsof not available, try netstat
                    result = subprocess.run(['netstat', '-tlnp'], capture_output=True, text=True)
                    lines = result.stdout.split('\n')
                    for line in lines:
                        if f':{port} ' in line and 'LISTEN' in line:
                            parts = line.split()
                            if len(parts) >= 7:
                                proc_info = parts[-1]
                                return f"Process info: {proc_info}"
        except Exception:
            pass
        return "Unknown process"

    def start(self, force=False):
        """Start the web server"""
        # Check if our server is already running
        pid_info = self.read_pid_file()
        if pid_info and self.is_process_running(pid_info['pid']):
            print(f"Server is already running (PID: {pid_info['pid']})")
            print(f"Access it at: http://{pid_info['host']}:{pid_info['port']}")
            return False
        
        # Remove stale PID file
        self.remove_pid_file()
        
        # Check if the requested port is available (unless forced)
        if not force and not self.is_port_available():
            port_usage = self.get_port_usage_info()
            print(f"⚠️  Port {self.port} is already in use (used by: {port_usage})")
            
            # Automatically find and use an alternative port
            alternative_port = self.find_available_port(self.port + 1)
            if alternative_port:
                print(f"🔄 Automatically switching to port {alternative_port}")
                self.port = alternative_port
            else:
                print("❌ No alternative ports found in the range")
                print("   Try specifying a different port with --port <number>")
                print("💡 Tip: Use --force to override port protection")
                return False
        elif force and not self.is_port_available():
            port_usage = self.get_port_usage_info()
            print(f"⚠️  Warning: Port {self.port} is busy (used by: {port_usage})")
            print(f"🔧 Force mode enabled - attempting to start anyway...")
        
        print(f"Starting production server on {self.host}:{self.port}...")
        
        # Initialize internal timer using shared file (for parent process)
        timer_value = set_internal_timer()
        self.shutdown_flag = False
        print(f"[DEBUG] Parent process: Internal timer initialized at {timer_value}")
        print("[DEBUG] Watchdog timers will be started in each worker process")
        
        # Start server in background
        if sys.platform == "win32":
            # Windows
            script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'server.py')
            cmd = [sys.executable, script_path, '_run_server', '--host', self.host, '--port', str(self.port)]
            subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            # Unix-like systems
            pid = os.fork()
            if pid == 0:
                # Child process
                os.setsid()
                self._run_server_process()
                sys.exit(0)
        
        # Wait a moment for server to start
        time.sleep(3)
        
        # Verify server started
        pid_info = self.read_pid_file()
        if pid_info and self.is_process_running(pid_info['pid']):
            print(f"✅ Server started successfully (PID: {pid_info['pid']})")
            print(f"🌐 Access it at: http://{self.host}:{self.port}")
            return True
        else:
            print("❌ Failed to start server")
            if force:
                print("   This might be due to the port conflict that was ignored")
            return False

    def _run_server_process(self):
        """Run the production server process with WebSocket support"""
        self.app.start_time = time.time()
        
        # Initialize timer in the worker process
        set_internal_timer()
        
        # Start the watchdog thread in each worker process
        self.watchdog_thread = threading.Thread(target=self._watchdog_timer, daemon=True)
        self.watchdog_thread.start()
        print(f"[DEBUG] Worker {os.getpid()}: Watchdog timer started - will shutdown after 5 minutes of inactivity")
        
        # Write PID file
        self.write_pid_file(os.getpid())
        
        # Setup signal handlers for graceful shutdown
        def signal_handler(signum, frame):
            print(f"\nReceived signal {signum}, shutting down...")
            self.shutdown_flag = True
            self.remove_pid_file()
            sys.exit(0)
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        try:
            # Redirect stdout/stderr to log file for background operation
            if not sys.stdout.isatty():
                log_file = open(self.log_file, 'a')
                sys.stdout = log_file
                sys.stderr = log_file
            
            # Use SocketIO server for WebSocket support
            print(f"Starting WebSocket-enabled server on {self.host}:{self.port}")
            print(f"WebSocket endpoint: ws://{self.host}:{self.port}/socket.io/")
            
            # Send startup notification
            self.websocket_service.send_system_notification('info', 
                f'WiSUN Applications Server started on {self.host}:{self.port}', 
                'system')
            
            # Try to use production WSGI server with WebSocket support
            try:
                # Run SocketIO server (includes HTTP and WebSocket support)
                self.websocket_service.run(
                    host=self.host,
                    port=self.port,
                    debug=False,
                    use_reloader=False,
                    log_output=False
                )
            except Exception as e:
                print(f"SocketIO server failed: {e}")
                print("Falling back to production WSGI server without WebSocket support...")
                
                # Fallback to production WSGI server (without WebSocket)
                try:
                    if sys.platform == "win32":
                        # Use Waitress for Windows (and as fallback)
                        from waitress import serve
                        print(f"Starting production server (Waitress) on {self.host}:{self.port}")
                        serve(self.app, host=self.host, port=self.port)
                    else:
                        # Try Gunicorn for Unix systems, fallback to Waitress
                        try:
                            import gunicorn.app.wsgiapp
                            print(f"Starting production server (Gunicorn) on {self.host}:{self.port}")
                            # Create Gunicorn application
                            sys.argv = [
                                'gunicorn',
                                '--bind', f'{self.host}:{self.port}',
                                '--workers', '4',
                                '--worker-class', 'sync',
                                '--timeout', '30',
                                '--keep-alive', '2',
                                '--max-requests', '1000',
                                '--max-requests-jitter', '100',
                                '--access-logfile', '-',
                                '--error-logfile', '-',
                                'service.http:app'
                            ]
                            gunicorn.app.wsgiapp.run()
                        except ImportError:
                            # Fallback to Waitress
                            from waitress import serve
                            print(f"Starting production server (Waitress) on {self.host}:{self.port}")
                            serve(self.app, host=self.host, port=self.port)
                except ImportError:
                    print("Error: Production WSGI server not available!")
                    print("Please install with: pip install waitress")
                    print("Exiting...")
                    sys.exit(1)
            
        except ImportError as e:
            print(f"Error: Required WebSocket libraries not available: {e}")
            print("Please install with: pip install flask-socketio eventlet")
            print("Exiting...")
            sys.exit(1)
        finally:
            self.remove_pid_file()

    def stop(self):
        """Stop the web server"""
        print("Stopping server...")
        
        # Set shutdown flag to stop watchdog thread
        self.shutdown_flag = True
        
        pid_info = self.read_pid_file()
        
        if not pid_info:
            print("No server appears to be running (no PID file found)")
            return False
        
        pid = pid_info['pid']
        
        if not self.is_process_running(pid):
            print(f"Server with PID {pid} is not running")
            self.remove_pid_file()
            return False
        
        print(f"Stopping server (PID: {pid})...")
        
        try:
            if sys.platform == "win32":
                # Windows
                subprocess.run(['taskkill', '/F', '/PID', str(pid)], check=True)
            else:
                # Unix-like systems
                os.kill(pid, signal.SIGTERM)
                
                # Wait for graceful shutdown
                for _ in range(10):
                    if not self.is_process_running(pid):
                        break
                    time.sleep(0.5)
                
                # Force kill if still running
                if self.is_process_running(pid):
                    os.kill(pid, signal.SIGKILL)
            
            self.remove_pid_file()
            print("Server stopped successfully")
            return True
            
        except Exception as e:
            print(f"Error stopping server: {e}")
            return False

    def check_port(self, host=None, port=None):
        """Check if a port is available"""
        host = host or self.host
        port = port or self.port
        
        print(f"Checking port {port} on {host}...")
        
        if self.is_port_available(host, port):
            print(f"✅ Port {port} is available")
            return True
        else:
            port_usage = self.get_port_usage_info(host, port)
            print(f"❌ Port {port} is busy")
            print(f"   Used by: {port_usage}")
            
            # Suggest alternatives
            print(f"\n🔍 Looking for alternative ports...")
            alternatives = []
            for i in range(1, 11):
                alt_port = port + i
                if self.is_port_available(host, alt_port):
                    alternatives.append(alt_port)
                    if len(alternatives) >= 3:  # Show up to 3 alternatives
                        break
            
            if alternatives:
                print(f"💡 Available alternatives: {', '.join(map(str, alternatives))}")
            else:
                print("❌ No nearby alternatives found")
            
            return False

    def status(self):
        """Check server status"""
        pid_info = self.read_pid_file()
        
        if not pid_info:
            print("Status: Not running (no PID file)")
            return False
        
        pid = pid_info['pid']
        
        if self.is_process_running(pid):
            uptime = time.time() - pid_info['start_time']
            print(f"Status: Running")
            print(f"PID: {pid}")
            print(f"Host: {pid_info['host']}")
            print(f"Port: {pid_info['port']}")
            print(f"Uptime: {uptime:.1f} seconds")
            print(f"URL: http://{pid_info['host']}:{pid_info['port']}")
            
            # Also check if the port is still available (someone else might have taken it)
            if not self.is_port_available(pid_info['host'], pid_info['port']):
                print("✅ Port is properly bound")
            else:
                print("⚠️  Warning: Port appears to be available (server might not be listening)")
            
            return True
        else:
            print(f"Status: Not running (PID {pid} not found)")
            self.remove_pid_file()
            return False

    def restart(self, force=False):
        """Restart the web server"""
        print("Restarting server...")
        self.stop()
        time.sleep(1)
        return self.start(force)


# Create a module-level app instance for Gunicorn
# This allows Gunicorn to find the app with 'service.http:app'
_server_instance = HttpServer()
app = _server_instance.app

# For direct execution
if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='HTTP Server Service')
    parser.add_argument('command', choices=['_run_server'], help='Internal command')
    parser.add_argument('--host', default=DEFAULT_HOST)
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    
    args = parser.parse_args()
    
    if args.command == '_run_server':
        server = HttpServer(args.host, args.port)
        server._run_server_process()
