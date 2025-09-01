#!/usr/bin/env python3
"""
WebSocket Service Module

Contains WebSocket functionality for real-time communication with WiSUN Applications.
"""

import uuid
import logging
from datetime import datetime
from flask_socketio import SocketIO, emit, disconnect
from flask import request


class WebSocketService:
    """WebSocket service for real-time messaging"""
    
    def __init__(self, app):
        """
        Initialize WebSocket service
        
        Args:
            app: Flask application instance
        """
        self.app = app
        self.connected_clients = {}
        self.message_queue = []
        self.max_queue_size = 1000
        
        # Create SocketIO instance
        self.app.config['SECRET_KEY'] = 'wisun_secret_key_' + str(uuid.uuid4())
        self.socketio = SocketIO(self.app, cors_allowed_origins="*", 
                                logger=False, engineio_logger=False)
        
        self._setup_handlers()
    
    def _setup_handlers(self):
        """Setup WebSocket event handlers"""
        
        @self.socketio.on('connect')
        def handle_connect():
            """Handle client connection"""
            client_id = str(uuid.uuid4())
            client_info = {
                'id': client_id,
                'connected_at': datetime.now().isoformat(),
                'sid': request.sid,
                'remote_addr': request.environ.get('REMOTE_ADDR', 'unknown')
            }
            
            self.connected_clients[request.sid] = client_info
            
            # Send welcome message
            emit('welcome', {
                'message': 'Connected to WiSUN Applications Server',
                'client_id': client_id,
                'server_time': datetime.now().isoformat(),
                'connected_clients': len(self.connected_clients)
            })
            
            # Send recent messages from queue
            for msg in self.message_queue[-10:]:  # Send last 10 messages
                emit('message', msg)
            
            print(f"[WebSocket] Client connected: {client_id} from {client_info['remote_addr']}")
            
            # Broadcast to other clients
            self.broadcast_message({
                'type': 'client_connected',
                'client_id': client_id,
                'connected_clients': len(self.connected_clients),
                'timestamp': datetime.now().isoformat()
            }, exclude_sid=request.sid)
        
        @self.socketio.on('disconnect')
        def handle_disconnect():
            """Handle client disconnection"""
            client_info = self.connected_clients.pop(request.sid, None)
            
            if client_info:
                print(f"[WebSocket] Client disconnected: {client_info['id']}")
                
                # Broadcast to other clients
                self.broadcast_message({
                    'type': 'client_disconnected',
                    'client_id': client_info['id'],
                    'connected_clients': len(self.connected_clients),
                    'timestamp': datetime.now().isoformat()
                })
        
        @self.socketio.on('ping')
        def handle_ping(data):
            """Handle ping from client"""
            emit('pong', {
                'timestamp': datetime.now().isoformat(),
                'client_data': data
            })
        
        @self.socketio.on('subscribe')
        def handle_subscribe(data):
            """Handle subscription to message channels"""
            channels = data.get('channels', [])
            client_info = self.connected_clients.get(request.sid)
            
            if client_info:
                client_info['subscribed_channels'] = channels
                emit('subscription_confirmed', {
                    'channels': channels,
                    'timestamp': datetime.now().isoformat()
                })
                print(f"[WebSocket] Client {client_info['id']} subscribed to: {channels}")
        
        @self.socketio.on('send_message')
        def handle_client_message(data):
            """Handle message from client"""
            client_info = self.connected_clients.get(request.sid)
            
            if client_info:
                message = {
                    'type': 'client_message',
                    'from_client': client_info['id'],
                    'message': data.get('message', ''),
                    'timestamp': datetime.now().isoformat()
                }
                
                # Broadcast to all other clients
                self.broadcast_message(message, exclude_sid=request.sid)
    
    def broadcast_message(self, message, channel=None, exclude_sid=None):
        """
        Broadcast message to all connected WebSocket clients
        
        Args:
            message: Message dictionary to broadcast
            channel: Optional channel filter
            exclude_sid: Optional session ID to exclude from broadcast
        """
        # Add to message queue
        message['id'] = str(uuid.uuid4())
        if 'timestamp' not in message:
            message['timestamp'] = datetime.now().isoformat()
        
        self.message_queue.append(message)
        
        # Trim queue if too large
        if len(self.message_queue) > self.max_queue_size:
            self.message_queue = self.message_queue[-self.max_queue_size:]
        
        # Broadcast to clients
        for sid, client_info in self.connected_clients.items():
            if exclude_sid and sid == exclude_sid:
                continue
            
            # Check channel subscription if specified
            if channel:
                subscribed_channels = client_info.get('subscribed_channels', [])
                if channel not in subscribed_channels:
                    continue
            
            try:
                self.socketio.emit('message', message, room=sid)
            except Exception as e:
                print(f"[WebSocket] Error sending message to {client_info['id']}: {e}")
    
    def send_provision_update(self, provision_id, status, message, progress=None):
        """
        Send provision status update via WebSocket
        
        Args:
            provision_id: Unique provision job ID
            status: Status (started, progress, completed, error)
            message: Status message
            progress: Optional progress percentage (0-100)
        """
        update_message = {
            'type': 'provision_update',
            'provision_id': provision_id,
            'status': status,
            'message': message,
            'timestamp': datetime.now().isoformat()
        }
        
        if progress is not None:
            update_message['progress'] = progress
        
        self.broadcast_message(update_message, channel='provision')
    
    def send_system_notification(self, level, message, category=None):
        """
        Send system notification via WebSocket
        
        Args:
            level: Notification level (info, warning, error)
            message: Notification message
            category: Optional category (system, provision, device)
        """
        notification = {
            'type': 'system_notification',
            'level': level,
            'message': message,
            'category': category or 'system',
            'timestamp': datetime.now().isoformat()
        }
        
        self.broadcast_message(notification, channel='notifications')
    
    def get_status(self):
        """Get WebSocket service status"""
        return {
            'connected_clients': len(self.connected_clients),
            'clients': [
                {
                    'id': client['id'],
                    'connected_at': client['connected_at'],
                    'remote_addr': client['remote_addr'],
                    'subscribed_channels': client.get('subscribed_channels', [])
                }
                for client in self.connected_clients.values()
            ],
            'message_queue_size': len(self.message_queue)
        }
    
    def run(self, host, port, **kwargs):
        """Run the SocketIO server"""
        return self.socketio.run(self.app, host=host, port=port, **kwargs)
