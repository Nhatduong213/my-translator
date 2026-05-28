import soundcard as sc

default = sc.default_speaker().name
print(f"Default speaker: {default}")

loopbacks = [m for m in sc.all_microphones(include_loopback=True)
             if 'loopback' in str(m).lower()]

matches = [m for m in loopbacks if default.lower() in str(m).lower()]
print(f"Loopback match: {matches[0] if matches else 'KHÔNG TÌM THẤY'}")
