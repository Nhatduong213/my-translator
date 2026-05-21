@echo off
echo Building Python Backend using PyInstaller...

python -m PyInstaller --onefile --name whisper-backend ^
  --add-data "backend/silero_vad.onnx;." ^
  --hidden-import=sounddevice ^
  --hidden-import=onnxruntime ^
  --hidden-import=ctranslate2 ^
  --hidden-import=faster_whisper ^
  backend/main.py

echo Build completed. The binary is at dist/whisper-backend.exe


