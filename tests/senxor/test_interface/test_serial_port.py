from unittest.mock import MagicMock

from serial.tools.list_ports_common import ListPortInfo

import senxor
from senxor.interface.serial_port import SerialConfig, SerialInterface, SerialPort
from senxor.interface.serial_port.core import SerialTransport


def _make_port_info(device: str = "COM5", vid: int = 0x1A86, pid: int = 0x7523) -> ListPortInfo:
    info = ListPortInfo(device=device)
    info.name = device
    info.vid = vid
    info.pid = pid
    return info


class TestSerialConfig:
    def test_defaults(self):
        cfg = SerialConfig()
        settings = cfg.to_serial_settings()
        assert settings == {
            "baudrate": 115200,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "xonxoff": False,
            "rtscts": False,
            "dsrdtr": False,
            "timeout": 1,
            "write_timeout": 0.2,
            "exclusive": True,
        }

    def test_custom_values(self):
        cfg = SerialConfig(baudrate=921600, timeout=2.5, rtscts=True)
        assert cfg.baudrate == 921600
        assert cfg.timeout == 2.5
        assert cfg.rtscts is True


class TestSerialPort:
    def test_from_str(self):
        port = SerialPort("COM3")
        assert port.name == "COM3"
        assert port.device == "COM3"
        assert port.vid is None
        assert port.pid is None
        assert port.config == SerialConfig()
        assert repr(port) == "SerialPort(port='COM3')"

    def test_from_str_with_baudrate_and_config(self):
        cfg = SerialConfig(baudrate=460800, timeout=3.0)
        port = SerialPort("/dev/ttyUSB0", config=cfg, baudrate=921600)
        assert port.name == "/dev/ttyUSB0"
        assert port.device == "/dev/ttyUSB0"
        assert port.config.baudrate == 921600
        assert port.config.timeout == 3.0

    def test_from_list_port_info_third_party(self):
        info = _make_port_info("COM9", vid=0x1A86, pid=0x7523)
        port = SerialPort(info, baudrate=921600)
        assert port.name == "COM9"
        assert port.device == "COM9"
        assert port.vid == 0x1A86
        assert port.pid == 0x7523
        assert port.config.baudrate == 921600


class TestSerialInterfaceAndTransport:
    def test_reopening_discards_previous_stream_and_acknowledgements(self):
        iface = SerialInterface(SerialPort("COM3"))
        processor = iface.processor
        processor._buffer.put(b"partial frame")
        processor.gfra_queue.append((None, b"old frame"))
        processor.rreg_queue.append(1)
        processor.wreg_queue.append(True)
        processor.rrse_queue.append({1: 2})
        processor.no_module_event.set()
        processor._fatal_error = ("old error", RuntimeError("old error"))

        processor._on_reader_started()

        assert len(processor._buffer) == 0
        assert not processor.gfra_queue
        assert not processor.rreg_queue
        assert not processor.wreg_queue
        assert not processor.rrse_queue
        assert not processor.no_module_event.is_set()
        assert processor._fatal_error is None

    def test_allows_third_party_device(self):
        info = _make_port_info("COM9", vid=0x1A86, pid=0x7523)
        iface = SerialInterface(SerialPort(info, baudrate=921600))
        assert iface.transport.config.baudrate == 921600

    def test_interface_overrides_port_config(self):
        port = SerialPort("COM3", config=SerialConfig(baudrate=460800, timeout=2.0))
        iface = SerialInterface(port, baudrate=921600)
        assert iface.transport.config.baudrate == 921600
        assert iface.transport.config.timeout == 2.0

    def test_transport_open_applies_config(self):
        port = SerialPort("COM3", baudrate=921600)
        transport = SerialTransport(port)
        mock_ser = MagicMock()
        mock_ser.is_open = False
        transport.ser = mock_ser

        transport.open()

        assert mock_ser.port == "COM3"
        mock_ser.apply_settings.assert_called_once_with(SerialConfig(baudrate=921600).to_serial_settings())
        mock_ser.open.assert_called_once()


class TestConnectWithCustomSerialPort:
    def test_connect_with_port_baudrate(self):
        dev = senxor.connect(SerialPort("COM3", baudrate=921600), auto_open=False)
        assert dev.name == "COM3"
        assert isinstance(dev.interface, SerialInterface)
        assert dev.interface.transport.config.baudrate == 921600

    def test_connect_with_kwarg_override(self):
        cfg = SerialConfig(baudrate=921600, rtscts=True)
        dev = senxor.connect(SerialPort("COM3"), config=cfg, auto_open=False)
        assert isinstance(dev.interface, SerialInterface)
        assert dev.interface.transport.config == cfg
