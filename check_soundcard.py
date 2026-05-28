import soundcard as sc

print("=== SPEAKERS (for loopback) ===")
for sp in sc.all_speakers():
    print(sp)

print("\n=== MICROPHONES ===")
for mic in sc.all_microphones(include_loopback=True):
    print(mic)
