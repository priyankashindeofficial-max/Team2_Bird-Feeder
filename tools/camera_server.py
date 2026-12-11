
from flask import Flask, Response, render_template_string
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput
from threading import Condition
import io

app = Flask(__name__)

class StreamingOutput(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = bytes(buf)
            self.condition.notify_all()
        return len(buf)

output = StreamingOutput()

camera = Picamera2()
camera.configure(
    camera.create_video_configuration(
        main={"size": (640, 480), "format": "YUV420"}
    )
)

@app.route("/")
def index():
    return """
    <html>
    <head>
        <title>Raspberry Pi Camera</title>
    </head>
    <body style="text-align:center; font-family:Arial">
        <h1>Raspberry Pi 5 Live Camera</h1>
        <img src="/video_feed" width="640">
        <h3>Camera is streaming!</h3>
    </body>
    </html>
    """

@app.route("/video_feed")
def video_feed():
    def generate():
        while True:
            with output.condition:
                output.condition.wait()
                frame = output.frame

            if frame:
                yield (
                    b'--frame\r\n'
                    b'Content-Type: image/jpeg\r\n\r\n'
                    + frame + b'\r\n'
                )

    return Response(
        generate(),
        mimetype="multipart/x-mixed-replace; boundary=frame"
    )

if __name__ == "__main__":
    try:
        camera.start_recording(
            JpegEncoder(),
            FileOutput(output)
        )

        print("Camera server started!")
        print("Open http://<pi-ip-address>:8000  (find it with: hostname -I)")

        app.run(
            host="0.0.0.0",
            port=8000,
            threaded=True,
            debug=False,
            use_reloader=False
        )
    finally:
        camera.stop_recording()




