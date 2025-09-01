#!/usr/bin/env python3
"""
WebSocket Service Module

Contains WebSocket functionality for real-time communication.
"""

import os
import time
import threading
from flask_socketio import SocketIO, emit
from common_executor import ExecutionMode, ProvisionMode
from service.provision_json import ProvisionRequest


def get_internal_timer():
    """Get the internal timer timestamp from shared file"""
    from pathlib import Path
    TIMER_FILE = Path(__file__).parent.parent / 'internal_timer.timestamp'
    try:
        if TIMER_FILE.exists():
            with open(TIMER_FILE, 'r') as f:
                return float(f.read().strip())
    except (ValueError, FileNotFoundError, OSError):
        pass
    return None


def set_internal_timer(timestamp=None):
    """Set the internal timer timestamp in shared file"""
    from pathlib import Path
    TIMER_FILE = Path(__file__).parent.parent / 'internal_timer.timestamp'
    if timestamp is None:
        timestamp = time.time()
    try:
        with open(TIMER_FILE, 'w') as f:
            f.write(str(timestamp))
        return timestamp
    except OSError:
        return None


class WebSocketService:
    """WebSocket service management class"""
    
    def __init__(self, app, common_executor, shutdown_flag_ref):
        self.app = app
        self.common_executor = common_executor
        self.shutdown_flag_ref = shutdown_flag_ref
        
        # Initialize SocketIO with WebSocket-only transport
        self.socketio = SocketIO(
            self.app,
            cors_allowed_origins="*",
            transport=['websocket', 'polling'],  # Allow both transports for better compatibility
            engineio_logger=True,  # Enable logging to debug connection issues
            socketio_logger=True,
            async_mode='eventlet',  # Use eventlet for better production performance
            ping_interval=120,  # Send ping every 2 minutes (instead of 25 seconds)
            ping_timeout=60,    # Wait 1 minute for pong response (instead of 20 seconds)
            allow_upgrades=True
        )
        
        self._setup_websocket_handlers()
    
    def _setup_websocket_handlers(self):
        """Setup WebSocket event handlers"""
        
        @self.socketio.on('connect')
        def handle_connect():
            """Handle WebSocket client connection"""
            print("WebSocket client connected")
            emit('connection_status', {'status': 'connected', 'message': 'Connected to WiSUN Applications Server'})
        
        @self.socketio.on('disconnect')
        def handle_disconnect():
            """Handle WebSocket client disconnection"""
            print("WebSocket client disconnected")
        
        @self.socketio.on('timer_status')
        def handle_timer_status():
            """Handle timer status request via WebSocket"""
            timer_value = get_internal_timer()
            if timer_value:
                current_time = time.time()
                elapsed_time = current_time - timer_value
                remaining_time = max(0, 300 - elapsed_time)  # 5 minutes = 300 seconds
                
                response = {
                    'timer_initialized': True,
                    'worker_pid': os.getpid(),
                    'current_time': current_time,
                    'timer_start': timer_value,
                    'elapsed_seconds': elapsed_time,
                    'remaining_seconds': remaining_time,
                    'will_shutdown_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(timer_value + 300)),
                    'shutdown_flag': self.shutdown_flag_ref()
                }
            else:
                response = {
                    'timer_initialized': False,
                    'worker_pid': os.getpid(),
                    'message': 'Timer not initialized yet'
                }
            
            emit('timer_status_response', response)
        
        @self.socketio.on('reset_timer')
        def handle_reset_timer():
            """Handle timer reset request via WebSocket"""
            old_timer = get_internal_timer()
            new_timer = set_internal_timer()
            print(f"[DEBUG] Worker {os.getpid()}: Timer manually reset via WebSocket from {old_timer} to {new_timer}")
            
            response = {
                'status': 'timer_reset',
                'previous_timer': old_timer,
                'new_timer': new_timer,
                'time_remaining': 300 - (time.time() - new_timer) if new_timer else 0
            }
            
            emit('timer_reset_response', response)
            # Also broadcast to all connected clients
            self.socketio.emit('timer_updated', response)
        
        @self.socketio.on('execute_job')
        def handle_execute_job(data):
            """Handle job execution request via WebSocket"""
            try:
                job_config = ProvisionRequest.from_json(data)
            except Exception as e:
                emit('job_error', {'error': 'Invalid job config', 'message': str(e)})
                return
            
            try:
                # Execute the provisioning job using the common executor
                if job_config.mode == ProvisionMode.CPMS:
                    result = self.common_executor.execute(ProvisionMode.CPMS, job_config)
                elif job_config.mode == ProvisionMode.SERCA:
                    result = self.common_executor.execute(ProvisionMode.SERCA, job_config)
                else:
                    emit('job_error', {'error': 'Unknown execution mode'})
                    return
                
                emit('job_success', {'status': 'success', 'result': result, 'message': 'DDP job executed successfully'})
            except Exception as e:
                emit('job_error', {'error': 'Execution failed', 'message': str(e)})
    
    def broadcast_timer_update(self):
        """Broadcast timer status to all connected WebSocket clients"""
        timer_value = get_internal_timer()
        if timer_value:
            current_time = time.time()
            elapsed_time = current_time - timer_value
            remaining_time = max(0, 300 - elapsed_time)
            
            message = {
                'timer_initialized': True,
                'elapsed_seconds': elapsed_time,
                'remaining_seconds': remaining_time,
                'timestamp': current_time
            }
            
            self.socketio.emit('timer_broadcast', message)
    
    def start_timer_broadcast_loop(self):
        """Start periodic timer broadcasts to WebSocket clients"""
        def timer_broadcast_loop():
            while not self.shutdown_flag_ref():
                time.sleep(5)  # Broadcast every 5 seconds
                if not self.shutdown_flag_ref():
                    self.broadcast_timer_update()
        
        timer_thread = threading.Thread(target=timer_broadcast_loop, daemon=True)
        timer_thread.start()
        return timer_thread
