"""Example of connecting to a UART Senxor device via a custom serial port."""

from senxor import connect
from senxor.interface.serial_port import SerialPort
from senxor.log import setup_console_logger

if __name__ == "__main__":
    setup_console_logger()

    # Specify the serial port name and baudrate directly.
    port = SerialPort("COM3", baudrate=921600)

    # Or pass a SerialConfig for full control over serial parameters:
    # from senxor.interface.serial_port import SerialConfig
    # config = SerialConfig(baudrate=921600, timeout=2.0)
    # port = SerialPort("COM3", config=config)

    with connect(port) as dev:
        print(f"Connected: {dev.name}, shape={dev.get_shape()}")

        dev.start_stream()
        header, frame = dev.read()
        print(f"Frame received: shape={frame.shape}, dtype={frame.dtype}, header={header}")
        dev.stop_stream()
