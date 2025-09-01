# WebSocket Message System Documentation

## Overview
The WiSUN Applications Server now includes a comprehensive WebSocket message system that enables real-time communication between the server and connected clients. This system is built on top of Flask-SocketIO and provides bidirectional communication for monitoring provision processes, system notifications, and client interactions.

## Features

- **Real-time messaging** between server and clients
- **Message broadcasting** to all connected clients
- **Channel-based subscriptions** for filtered messaging
- **Provision status updates** with progress tracking
- **System notifications** with different severity levels
- **Client management** with connection tracking
- **Message queue** with history for new clients

## Connection

### WebSocket Endpoint
```
ws://localhost:8080/socket.io/
```

### HTTP Endpoints
- `GET /api/websocket/status` - Get WebSocket connection status
- `POST /api/websocket/broadcast` - Broadcast message via API
- `POST /api/websocket/notify` - Send system notification via API

## Client Events

### Outgoing Events (Client → Server)

#### `connect`
Automatically sent when client connects to the server.

#### `ping`
Send a ping to test connectivity.
```javascript
socket.emit('ping', {
    message: 'test ping',
    timestamp: new Date().toISOString()
});
```

#### `subscribe`
Subscribe to specific message channels.
```javascript
socket.emit('subscribe', {
    channels: ['provision', 'notifications', 'system']
});
```

#### `send_message`
Send a message to other connected clients.
```javascript
socket.emit('send_message', {
    message: 'Hello from client!'
});
```

### Incoming Events (Server → Client)

#### `welcome`
Sent when client first connects.
```javascript
{
    message: 'Connected to WiSUN Applications Server',
    client_id: 'uuid-string',
    server_time: '2025-08-19T10:30:00.000Z',
    connected_clients: 3
}
```

#### `message`
General message event for all broadcasts.
```javascript
{
    id: 'message-uuid',
    type: 'provision_update',
    timestamp: '2025-08-19T10:30:00.000Z',
    // ... additional data based on message type
}
```

#### `pong`
Response to ping.
```javascript
{
    timestamp: '2025-08-19T10:30:00.000Z',
    client_data: { /* original ping data */ }
}
```

#### `subscription_confirmed`
Confirms channel subscription.
```javascript
{
    channels: ['provision', 'notifications'],
    timestamp: '2025-08-19T10:30:00.000Z'
}
```

## Message Types

### Provision Updates
```javascript
{
    type: 'provision_update',
    provision_id: 'job-uuid',
    status: 'started|progress|completed|error',
    message: 'Status description',
    progress: 75, // Optional percentage (0-100)
    timestamp: '2025-08-19T10:30:00.000Z'
}
```

### System Notifications
```javascript
{
    type: 'system_notification',
    level: 'info|warning|error',
    message: 'Notification message',
    category: 'system|provision|device',
    timestamp: '2025-08-19T10:30:00.000Z'
}
```

### Client Events
```javascript
{
    type: 'client_connected|client_disconnected',
    client_id: 'uuid-string',
    connected_clients: 4,
    timestamp: '2025-08-19T10:30:00.000Z'
}
```

### Client Messages
```javascript
{
    type: 'client_message',
    from_client: 'sender-uuid',
    message: 'Message content',
    timestamp: '2025-08-19T10:30:00.000Z'
}
```

## Channel Subscriptions

Clients can subscribe to specific channels to receive filtered messages:

- **`provision`** - Provision job updates and status changes
- **`notifications`** - System notifications and alerts
- **`system`** - System events (server startup, shutdown, etc.)
- **`device`** - Device-specific events and status

## API Integration

### Broadcasting Messages
```bash
curl -X POST http://localhost:8080/api/websocket/broadcast \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Custom broadcast message",
    "type": "custom_broadcast",
    "channel": "system"
  }'
```

### Sending Notifications
```bash
curl -X POST http://localhost:8080/api/websocket/notify \
  -H "Content-Type: application/json" \
  -d '{
    "level": "warning",
    "message": "System maintenance scheduled",
    "category": "system"
  }'
```

### Checking Connection Status
```bash
curl http://localhost:8080/api/websocket/status
```

## Python Client Example

```python
import socketio

# Create client
sio = socketio.Client()

@sio.on('connect')
def on_connect():
    print('Connected to server')
    
@sio.on('message')
def on_message(data):
    print(f"Received: {data}")

# Connect and subscribe
sio.connect('http://localhost:8080')
sio.emit('subscribe', {'channels': ['provision', 'notifications']})

# Send a message
sio.emit('send_message', {'message': 'Hello from Python!'})
```

## JavaScript Client Example

```javascript
// Connect to server
const socket = io('http://localhost:8080');

// Handle connection
socket.on('connect', function() {
    console.log('Connected to server');
    
    // Subscribe to channels
    socket.emit('subscribe', {
        channels: ['provision', 'notifications', 'system']
    });
});

// Handle messages
socket.on('message', function(data) {
    console.log('Message received:', data);
    
    if (data.type === 'provision_update') {
        updateProvisionStatus(data);
    } else if (data.type === 'system_notification') {
        showNotification(data);
    }
});

// Send a message
function sendMessage(text) {
    socket.emit('send_message', {
        message: text
    });
}
```

## Security Considerations

- The WebSocket server accepts connections from all origins (`cors_allowed_origins="*"`)
- No authentication is currently implemented
- Consider implementing authentication and authorization for production use
- Message rate limiting is not implemented

## Dependencies

The WebSocket functionality requires the following Python packages:

```bash
pip install flask-socketio eventlet
```

For Python clients:
```bash
pip install python-socketio
```

## Testing

### HTML Client
Open `websocket_client.html` in a web browser to test the WebSocket functionality with a graphical interface.

### Python Client
Run the example Python client:
```bash
python websocket_client_example.py
```

### Manual Testing
Use the API endpoints to test message broadcasting:

```bash
# Test system notification
curl -X POST http://localhost:8080/api/websocket/notify \
  -H "Content-Type: application/json" \
  -d '{"level": "info", "message": "Test notification", "category": "test"}'

# Test broadcast
curl -X POST http://localhost:8080/api/websocket/broadcast \
  -H "Content-Type: application/json" \
  -d '{"message": "Test broadcast", "type": "test"}'
```

## Integration with Provision System

The WebSocket system is designed to integrate with the provision system to provide real-time updates:

1. **Job Started**: Notify clients when a provision job begins
2. **Progress Updates**: Send progress updates during key steps
3. **Completion**: Notify when job completes successfully
4. **Errors**: Send error notifications if provision fails

Example integration in provision code:
```python
# In provision function
server.send_provision_update(job_id, 'started', 'Provision job started')
server.send_provision_update(job_id, 'progress', 'Connecting to device', 25)
server.send_provision_update(job_id, 'progress', 'Writing certificates', 75)
server.send_provision_update(job_id, 'completed', 'Provision successful', 100)
```
