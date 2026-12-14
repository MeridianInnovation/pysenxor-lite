# Copyright (c) 2025-2026 Meridian Innovation. All rights reserved.

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any, cast

from serial import PortNotOpenError, Serial, SerialException
from serial.tools import list_ports

from senxor.consts import SENXOR_PRODUCT_ID, SENXOR_VENDER_ID
from senxor.error import SenxorLostConnectionError, SenxorNotConnectedError
from senxor.interface.protocol import IDevice
from senxor.interface.serial_port.base import SerialInterfaceBase, SerialTransportBase

if TYPE_CHECKING:
    from serial.tools.list_ports_common import ListPortInfo


def is_serial_port_senxor(port: ListPortInfo) -> bool:
    """Check if the serial port is a senxor device."""
    return (port.vid == SENXOR_VENDER_ID) and (port.pid in SENXOR_PRODUCT_ID)


def list_senxor_serial_ports(exclude_open_ports: bool = True) -> list[SerialPort]:
    """List all the senxor serial ports.

    Parameters
    ----------
    exclude_open_ports : bool, optional
        If True, exclude the ports that are currently open (in use).
        Default is True.

    """
    ports = list_ports.comports()
    senxor_ports = []
    for port in ports:
        if not is_serial_port_senxor(port):
            continue
        if exclude_open_ports:
            try:
                s = Serial(port.device, exclusive=True)
                s.close()
            except SerialException:
                continue
        senxor_ports.append(SerialPort(port))
    return senxor_ports


@dataclass(frozen=True)
class SerialConfig:
    """Configuration for a serial port connection.

    Attributes
    ----------
    baudrate : int, optional
        Baud rate in bits per second, by default 115200.
    bytesize : int, optional
        Number of data bits, by default 8.
    parity : str, optional
        Parity checking mode (``"N"``, ``"E"``, ``"O"``, ``"M"``, ``"S"``), by default ``"N"``.
    stopbits : float, optional
        Number of stop bits, by default 1.
    xonxoff : bool, optional
        Enable software flow control, by default False.
    rtscts : bool, optional
        Enable hardware (RTS/CTS) flow control, by default False.
    dsrdtr : bool, optional
        Enable hardware (DSR/DTR) flow control, by default False.
    timeout : float | None, optional
        Read timeout in seconds, by default 1.
    write_timeout : float | None, optional
        Write timeout in seconds, by default 0.2.
    exclusive : bool, optional
        Set exclusive access mode, by default True.

    """

    baudrate: int = 115200
    bytesize: int = 8
    parity: str = "N"
    stopbits: float = 1
    xonxoff: bool = False
    rtscts: bool = False
    dsrdtr: bool = False
    timeout: float | None = 1
    write_timeout: float | None = 0.2
    exclusive: bool = True

    def to_serial_settings(self) -> dict[str, Any]:
        """Convert to a settings dictionary for ``serial.Serial.apply_settings``."""
        return asdict(self)


class SerialPort(IDevice):
    """Serial port device descriptor.

    Parameters
    ----------
    port : str | ListPortInfo
        Port name (e.g., ``"COM3"`` or ``"/dev/ttyUSB0"``) or a ``ListPortInfo``
        instance returned by ``serial.tools.list_ports``.
    config : SerialConfig | None, optional
        Serial port configuration. Uses :class:`SerialConfig` defaults if None.
    baudrate : int | None, optional
        Optional baud rate override.

    """

    INTERFACE_TYPE = "serial"

    def __init__(
        self,
        port: str | ListPortInfo,
        *,
        config: SerialConfig | None = None,
        baudrate: int | None = None,
    ):
        self.port = port
        resolved_config = config or SerialConfig()
        if baudrate is not None:
            resolved_config = replace(resolved_config, baudrate=baudrate)
        self.config = resolved_config

    @property
    def name(self) -> str:
        if isinstance(self.port, str):
            return self.port
        return self.port.name

    @property
    def device(self) -> str:
        if isinstance(self.port, str):
            return self.port
        return self.port.device

    @property
    def vid(self) -> int | None:
        if isinstance(self.port, str):
            return None
        return self.port.vid

    @property
    def pid(self) -> int | None:
        if isinstance(self.port, str):
            return None
        return self.port.pid

    def __repr__(self) -> str:
        if self.config == SerialConfig():
            return f"SerialPort(port={self.port!r})"
        return f"SerialPort(port={self.port!r}, config={self.config!r})"

    def __str__(self) -> str:
        return f"SerialPort {self.name}"


class SerialTransport(SerialTransportBase):
    def __init__(self, device: SerialPort, config: SerialConfig | None = None):
        super().__init__(device)
        self.config = config or device.config
        self.ser: Serial = Serial()

    @property
    def is_open(self) -> bool:
        return self.ser.is_open

    def open(self) -> None:
        device = cast("SerialPort", self.device)
        if self.ser.is_open:
            return
        self.ser.port = device.device
        self.ser.apply_settings(self.config.to_serial_settings())
        self.ser.open()

    def close(self) -> None:
        self.ser.close()

    def cancel_read(self) -> None:
        self.ser.cancel_read()

    def read(self) -> bytes:
        try:
            data = self.ser.read(self.ser.in_waiting or 1)
        except Exception as e:
            if isinstance(e, PortNotOpenError):
                raise SenxorNotConnectedError from e
            elif isinstance(e, SerialException):
                raise SenxorLostConnectionError from e
            else:
                raise e
        else:
            return data

    def write(self, data: bytes) -> None:
        try:
            self.ser.write(data)
        except Exception as e:
            if isinstance(e, PortNotOpenError):
                raise SenxorNotConnectedError from e
            elif isinstance(e, SerialException):
                raise SenxorLostConnectionError from e
            else:
                raise e


class SerialInterface(SerialInterfaceBase):
    """Serial interface for Senxor devices.

    Parameters
    ----------
    device : SerialPort
        The serial port device to connect to.
    config : SerialConfig | None, optional
        Serial configuration overriding ``device.config``.
    baudrate : int | None, optional
        Optional baud rate override.

    """

    TRANSPORT_CLASS = SerialTransport

    def __init__(
        self,
        device: SerialPort,
        *,
        config: SerialConfig | None = None,
        baudrate: int | None = None,
    ):
        resolved_config = config or device.config
        if baudrate is not None:
            resolved_config = replace(resolved_config, baudrate=baudrate)
        super().__init__(device, config=resolved_config)

    @property
    def device(self) -> SerialPort:
        return cast("SerialPort", self._device)

    @classmethod
    def list_devices(cls) -> list[SerialPort]:
        return list_senxor_serial_ports()
