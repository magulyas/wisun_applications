import enum
import os
import sys
import threading
from datetime import datetime

from service.websocket import WebSocketService
import wisun.common
import wisun.command
import wisun.response
import ddp.command
import ddp.response
import ddp.commander
from ddp.rtt import SerialWire
import SigningServer
import os

class ExecutionMode(enum.Enum):
    CLI = 1
    WEB_SERVICE = 2

class ProvisionMode(enum.Enum):
    CPMS = 1
    SERCA = 2

class LoggerInterface:
    """Logger interface that adapts based on execution mode"""
    
    def __init__(self, mode: ExecutionMode, websocket_service : WebSocketService):
        self._mode = mode
        self._websocket_service = websocket_service
    
    def info(self, message, *args):
        """Log info level message"""
        formatted_msg = message % args if args else message
        if self._mode == ExecutionMode.CLI:
            print(f"[INFO] {formatted_msg}")
        elif self._mode == ExecutionMode.WEB_SERVICE:
            if self._websocket_service:
                self._websocket_service.send_message('log', {'level': 'info', 'message': formatted_msg})
            else:
                # Fallback to print if websocket service is not available
                print(f"[INFO] {formatted_msg}")
    
    def warning(self, message, *args):
        """Log warning level message"""
        formatted_msg = message % args if args else message
        if self._mode == ExecutionMode.CLI:
            print(f"[WARNING] {formatted_msg}")
        elif self._mode == ExecutionMode.WEB_SERVICE:
            if self._websocket_service:
                self._websocket_service.send_message('log', {'level': 'warning', 'message': formatted_msg})
            else:
                # Fallback to print if websocket service is not available
                print(f"[WARNING] {formatted_msg}")
    
    def error(self, message, *args):
        """Log error level message"""
        formatted_msg = message % args if args else message
        if self._mode == ExecutionMode.CLI:
            print(f"[ERROR] {formatted_msg}", file=sys.stderr)
        elif self._mode == ExecutionMode.WEB_SERVICE:
            if self._websocket_service:
                self._websocket_service.send_message('log', {'level': 'error', 'message': formatted_msg})
            else:
                # Fallback to stderr if websocket service is not available
                print(f"[ERROR] {formatted_msg}", file=sys.stderr)

class CommonExecutor:
    def __init__(self, mode: ExecutionMode, websocket_service: WebSocketService):
        self._mode = mode
        self._websocket_service = websocket_service

        self.logger = LoggerInterface(mode, websocket_service)
        self.lock = threading.Lock()

    @property
    def mode(self):
        return self._mode

    def execute(self, prov_mode : ProvisionMode, *args, **kwargs):
        with self.lock:
            if(prov_mode == ProvisionMode.CPMS):
                return self.__cpms(*args, **kwargs)
            elif(prov_mode == ProvisionMode.SERCA):
                return self.__serca(*args, **kwargs)

    def __cpms(self, args):
        try:
            soc = wisun.common.socs[args.soc]
        except KeyError:
            print(f'Error: {args.soc} is not a supported SoC type', file=sys.stderr)
            exit(1)

        with open(args.prov_img, 'rb') as f:
            provisioning_app = f.read()

        # Connect to the device
        self.logger.info("Opening SerialWire connection to the device")
        jlink_xml = os.path.join(os.path.dirname(__file__), "jlink/JLinkDevices.xml")
        sw = SerialWire(soc['device'], args.jlink_ser, args.jlink_host, jlink_xml)
        sw.connect()
        sw.reset_and_halt()
        self.logger.info("Connection opened")

        try:
            # Retrieve device MAC
            self.logger.info("Retrieving device serial number")
            sn = sw.get_mac_address()
            self.logger.info("Device serial number: %s", sn)

            # Inject and run provisioning application
            self.logger.info("Injecting provisioning application")
            ram_addr = soc['ramstartaddress']
            sw.run_application(ram_addr, provisioning_app)
            sw.rtt_start()
            self.logger.info("Provisioning application running")

            # Initialize NVM
            self.logger.info("Initializing NVM")
            tx = ddp.command.InitializeNvm(soc['nvm3inststartaddress'], soc['nvm3instsize'])
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp = ddp.response.InitializeNvm(rx)
            assert resp.status == 0, f"Failure during NVM initialization ({resp.status})"
            self.logger.info("NVM initialized")

            # Generate Wi-SUN key-pair
            self.logger.info("Generating Wi-SUN key pair on the device")
            tx = wisun.command.GenerateKeyPair(0x100)
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp = wisun.response.GenerateKeyPair(rx)
            assert resp.status in (0, 19), f"Failure during Wi-SUN key pair generation ({resp.status})"
            if resp.status == 19:
                self.logger.warning("Wi-SUN key pair already exists")
            else:
                self.logger.info("Wi-SUN key pair generated")

            # Generate Wi-SUN CSR
            self.logger.info("Generating Wi-SUN CSR on the device")
            tx = wisun.command.GenerateCsr(0x100)
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp = wisun.response.GenerateCsr(rx)
            assert resp.status == 0, f"Failure during Wi-SUN CSR generation ({resp.status})"
            self.logger.info("Wi-SUN CSR generated")

            # Generate Wi-SUN device certificate
            self.logger.info("Generating Wi-SUN device certificate")
            device, batch, root = SigningServer.GetCerts(resp.csr, sn, args.config)
            self.logger.info("Wi-SUN device certificate generated")

            # Write Wi-SUN device certificate into NVM
            self.logger.info("Saving Wi-SUN device certificate into NVM")
            tx = ddp.command.WriteNvm(0x100, device)
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp_device = ddp.response.WriteNvm(rx)
            assert resp_device.status == 0, f"Failure saving Wi-SUN device certificate into NVM ({resp_device.status})"
            self.logger.info("Wi-SUN device certificate saved")

            # Write Wi-SUN batch certificate into NVM
            self.logger.info("Saving Wi-SUN batch certificate into NVM")
            tx = ddp.command.WriteNvm(0x101, batch)
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp_batch = ddp.response.WriteNvm(rx)
            assert resp_batch.status == 0, f"Failure saving Wi-SUN batch certificate into NVM ({resp_batch.status})"
            self.logger.info("Wi-SUN batch certificate saved")

            # Write Wi-SUN root certificate into NVM
            self.logger.info("Saving Wi-SUN root certificate into NVM")
            tx = ddp.command.WriteNvm(0x102, root)
            sw.rtt_send(tx)
            rx = sw.rtt_receive()
            resp_root = ddp.response.WriteNvm(rx)
            assert resp_root.status == 0, f"Failure saving Wi-SUN root certificate into NVM ({resp_root.status})"
            self.logger.info("Wi-SUN root certificate saved")
            
            return {
                'success': True,
                'device_serial': sn,
                'certificates': ['device', 'batch', 'root']
            }
            
        finally:
            sw.rtt_stop()
            sw.reset()
            sw.close()

    def __serca(self, args):
        # Implementation for SERC-A mode
        pass
