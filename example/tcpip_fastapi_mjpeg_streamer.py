"""FastAPI MJPEG Streamer for Senxor thermal cameras.

External dependencies:
- fastapi
- uvicorn
- opencv-python
"""

import asyncio
from contextlib import asynccontextmanager

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse

import senxor
from senxor.interface.tcpip_serial import TCPIPPort
from senxor.log import get_logger, setup_console_logger
from senxor.proc import enlarge, normalize

setup_console_logger("INFO")
logger = get_logger("fastapi_tcpip_streamer")

# Network configuration for the ESP32 / Senxor device
# SENSOR_IP = "192.168.0.176"
SENSOR_IP = "192.168.2.74"
SENSOR_PORT = 3333


class SenxorWorker:
    def __init__(self, senxor_device):
        self.latest_jpeg_frame = None
        self.senxor_device = senxor_device

    async def senxor_worker(self):
        """Background coroutine fetching raw arrays and encoding JPEG frames."""
        logger.info("senxor_worker_started")
        try:
            while True:
                if self.senxor_device is not None:
                    # Non-blocking read across the TCP socket
                    _, thermal_raw = self.senxor_device.read(block=False)
                    if thermal_raw is not None:
                        # Process raw float32 temperatures to colormapped image
                        norm_img = normalize(thermal_raw, dtype=np.uint8)
                        norm_img = enlarge(norm_img, 3)
                        color_img = cv2.applyColorMap(norm_img, cv2.COLORMAP_TURBO)

                        # Encode to JPEG buffer
                        ret, buffer = cv2.imencode(".jpg", color_img)
                        if ret:
                            self.latest_jpeg_frame = buffer.tobytes()

                # Yield control to the asyncio loop
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            logger.info("senxor_worker_cancelled")

    async def frame_generator(self):
        """Yields MJPEG frames to browser clients."""
        while True:
            if self.latest_jpeg_frame is not None:
                frame = self.latest_jpeg_frame
                self.latest_jpeg_frame = None
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")

            await asyncio.sleep(0.03)  # ~30 FPS network throttle


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager handling TCP connection startup and teardown."""
    # Option A: Connect directly via static IP & Port
    device = TCPIPPort(SENSOR_IP, SENSOR_PORT)

    # Option B: Fallback to TCP/IP auto-discovery if needed
    # devices = senxor.list_senxor("tcpip_serial")
    # if not devices:
    #     logger.error("no_tcpip_senxor_devices_found")
    #     yield
    #     return
    # device = devices[0]

    senxor_device = senxor.connect(device)
    senxor_device.set_frame_rate_divider(30)
    senxor_device.start_stream()
    logger.info("senxor_tcpip_connected", host=SENSOR_IP, port=SENSOR_PORT)

    worker_instance = SenxorWorker(senxor_device)
    worker_task = asyncio.create_task(worker_instance.senxor_worker())
    app.state.worker = worker_instance

    yield  # Application runs here

    # Cleanup upon server shutdown
    if worker_instance.senxor_device is not None:
        worker_instance.senxor_device.stop_stream()
        worker_instance.senxor_device.close()
        logger.info("senxor_tcpip_connection_closed")
    if worker_task is not None:
        worker_task.cancel()


app = FastAPI(title="Senxor TCP/IP Thermal Streamer", lifespan=lifespan)


@app.get("/")
async def index():
    html_content = """
    <html>
        <head>
            <title>Senxor Live Thermal Stream</title>
            <style>
                body { background-color: #121212; color: #eee; text-align: center; font-family: sans-serif; }
                img { border: 2px solid #333; margin-top: 20px; border-radius: 6px; }
            </style>
        </head>
        <body>
            <h1>Live CTM Stream (TCP/IP)</h1>
            <img src="/stream" alt="Thermal Stream" />
        </body>
    </html>
    """
    return HTMLResponse(content=html_content)


@app.get("/stream")
async def video_stream(request: Request):
    worker_instance: SenxorWorker | None = getattr(request.app.state, "worker", None)
    if worker_instance is None:
        return HTMLResponse("Worker not initialized", status_code=500)

    return StreamingResponse(
        worker_instance.frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


if __name__ == "__main__":
    logger.info("starting_server", url="http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
