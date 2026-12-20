"""Downloads the body-tracking model (about 30 MB) from Google's MediaPipe storage into models/. Run once."""
import hashlib
import urllib.request
from pathlib import Path

URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task"
SHA256 = "64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b"
DEST = Path(__file__).resolve().parent / "models" / "pose_landmarker_heavy.task"


def main():
    if DEST.exists() and hashlib.sha256(DEST.read_bytes()).hexdigest() == SHA256:
        print("The model is already here.")
        return
    print("Downloading the model (about 30 MB)...")
    data = urllib.request.urlopen(URL, timeout=60).read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("The download doesn't match the expected file. Nothing was saved. Try again.")
    DEST.parent.mkdir(exist_ok=True)
    DEST.write_bytes(data)
    print(f"Saved to {DEST}")


if __name__ == "__main__":
    main()
