#!/usr/bin/env python3
"""
Example demonstrating the new logger interface in CommonExecutor.

This script shows how the logger adapts based on execution mode:
- CLI mode: Uses print statements with [INFO], [WARNING], [ERROR] prefixes
- WEB_SERVICE mode: Sends messages via WebSocket service (or falls back to print)
"""

import sys
import os

# Add the current directory to the path to import the modules
sys.path.insert(0, os.path.dirname(__file__))

from common_executor import ExecutionMode, LoggerInterface

def demonstrate_cli_logging():
    """Demonstrate CLI logging mode"""
    print("=== CLI Mode Logging ===")
    logger = LoggerInterface(ExecutionMode.CLI)
    
    logger.info("This is an info message in CLI mode")
    logger.warning("This is a warning message in CLI mode")
    logger.error("This is an error message in CLI mode")
    print()

def demonstrate_web_service_logging_without_websocket():
    """Demonstrate WEB_SERVICE logging mode without websocket service (fallback)"""
    print("=== WEB_SERVICE Mode (without WebSocket service - fallback) ===")
    logger = LoggerInterface(ExecutionMode.WEB_SERVICE)
    
    logger.info("This is an info message in WEB_SERVICE mode (fallback)")
    logger.warning("This is a warning message in WEB_SERVICE mode (fallback)")
    logger.error("This is an error message in WEB_SERVICE mode (fallback)")
    print()

def demonstrate_web_service_logging_with_mock():
    """Demonstrate WEB_SERVICE logging mode with mock websocket service"""
    print("=== WEB_SERVICE Mode (with mock WebSocket service) ===")
    
    class MockWebSocketService:
        def send_system_notification(self, level, message, category):
            print(f"[WebSocket] {level.upper()}: {message} (category: {category})")
    
    mock_websocket = MockWebSocketService()
    logger = LoggerInterface(ExecutionMode.WEB_SERVICE, mock_websocket)
    
    logger.info("This is an info message sent via WebSocket")
    logger.warning("This is a warning message sent via WebSocket")
    logger.error("This is an error message sent via WebSocket")
    print()

if __name__ == '__main__':
    print("Logger Interface Demonstration")
    print("=" * 50)
    print()
    
    demonstrate_cli_logging()
    demonstrate_web_service_logging_without_websocket()
    demonstrate_web_service_logging_with_mock()
    
    print("Demonstration complete!")
