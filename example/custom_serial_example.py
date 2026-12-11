"""Example of connecting to a UART Senxor device via a custom serial port and config."""

import senxor
from senxor.interface.serial_port import SerialConfig, SerialPort  # noqa: F401
from senxor.log import setup_console_logger

if __name__ == "__main__":
    setup_console_logger()

    # Way 1: Specify port name and baudrate directly.
    port = SerialPort("COM9", baudrate=921600)

    # Way 2: Use SerialConfig for full serial parameter control.
    # config = SerialConfig(baudrate=921600, timeout=2.0, rtscts=False)
    # port = SerialPort("COM3", config=config)

    with senxor.connect(port) as dev:
        print(f"Connected: {dev.name}, shape={dev.get_shape()}")

        dev.start_stream()
        header, frame = dev.read()
        print(f"Frame received: shape={frame.shape}, dtype={frame.dtype}, header={header}")
        dev.stop_stream()
