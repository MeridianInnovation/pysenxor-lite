"""A example of how to stream frames from a TCP/IP port of a Senxor device and display them in a window using OpenCV.

External dependencies:
- opencv-python
"""

import cv2
import numpy as np

import senxor
from senxor.log import setup_console_logger
from senxor.proc import apply_colormap, colormaps, enlarge, normalize
from senxor.interface.tcpip_serial import TCPIPPort

cmap = colormaps["rainbow2"]
cmap = colormaps["turbo"]
cmap = colormaps["viridis"]
#cmap = get_colormaps("gnuplot2", namespace="mpl", n=255)
#cmap = get_colormaps("cubehelix", namespace="mpl", n=256)

if __name__ == "__main__":
    # Setup the logger based on structlog.
    # This is optional.
    setup_console_logger()

    # For some devices without mDNS, you can specify the host and port manually.
    # Example:
    device = TCPIPPort("192.168.2.74", 3333)
    # device = TCPIPPort("192.168.0.176", 3333)

    devices = senxor.list_senxor("tcpip_serial")
    print("devices:",  devices)
    devices = [device,]
    if not devices:
        raise ValueError("No devices found")

    print(devices[0])
    with senxor.connect(devices[0]) as dev:
        dev.set_frame_rate_divider(30)
        dev.start_stream()

        while True:
            header, frame = dev.read()

            image = normalize(frame, dtype=np.uint8)
            image = apply_colormap(image, cmap)
            image = enlarge(image, 6)

            image_bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
            cv2.imshow("senxor", image_bgr)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

        cv2.destroyAllWindows()
        dev.stop_stream()
