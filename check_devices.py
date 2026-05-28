import sounddevice as sd

devices = sd.query_devices()
apis = sd.query_hostapis()

print("=== ALL DEVICES ===")
for i, dev in enumerate(devices):
    api_name = apis[dev['hostapi']]['name']
    print(f"[{i}] {dev['name']} | API: {api_name} | in:{dev['max_input_channels']} out:{dev['max_output_channels']}")
