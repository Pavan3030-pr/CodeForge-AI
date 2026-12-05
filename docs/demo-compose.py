"""Edit genuine CI footage; never synthesize application actions or results."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

source = Path("demo-source/CodeForge_Actual_Browser_Execution.mp4")
out = Path("demo-output")
out.mkdir()
audio = Path("narration.wav")

def run(*args):
    subprocess.run(args, check=True)

def probe(path):
    return json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)]))

duration = float(probe(audio)["format"]["duration"])
assert 54 <= duration <= 57, duration
info = probe(source)
assert float(info["format"]["duration"]) >= 13.5
assert info["streams"][0]["width"] == 1600 and info["streams"][0]["height"] == 1000

# Genuine chronological screen recording. Editorial speed changes and holds
# give the recorded verification screens time to be read.
segments = [(0,1.0,8.9),(1.0,5.9,8.4),(5.9,7.8,9.2),
            (7.8,10.7,10.1),(10.7,13.65,6.7)]
filters = []
for i,(start,end,length) in enumerate(segments):
    speed = length/(end-start)
    filters.append(f"[0:v]trim=start={start}:end={end},setpts={speed}*(PTS-STARTPTS),fps=25[v{i}]")
filters.append("[v0][v1][v2][v3][v4]concat=n=5:v=1:a=0,tpad=stop_mode=clone:stop_duration=15,pad=1600:1200:0:60:color=0xF4F0EB,setsar=1[canvas]")
# Subtitles use generated narration timestamps. Visible labels keep the
# fixture scope unambiguous throughout; no secrets or fictional data.
captions = [
    (0.225,3.93,"A coding benchmark is only useful if its tasks can be tested."),
    (4.267,8.623,"Team TechGaint presents CodeForge AI, a coding task factory."),
    (8.938,13.103,"Here, the actual application connects to its FastAPI backend."),
    (13.36,16.931,"We open a recorded Harbor integration run and retrieve its evidence."),
    (17.312,20.95,"The validation lab independently verifies all five packages,"),
    (21.22,22.9,"covering five feature families."),
    (23.331,26.15,"We download the Harbor archive and check its checksum."),
    (26.559,30.35,"In the task inspector, every requirement maps to tests."),
    (30.781,33.75,"The original baseline fails, the reference passes,"),
    (33.88,36.2,"and the adversarial variants are detected."),
    (36.612,40.384,"Across this fixture run, thirty-five genuine Harbor trials"),
    (40.564,42.922,"establish repeatability and test strength."),
    (43.259,47.301,"This demonstration uses previously executed deterministic fixtures,"),
    (47.525,49.476,"not fresh autonomous generation."),
    (49.811,55.232,"CodeForge makes coding tasks auditable, reproducible, and evidence driven.")
]
def ts(t):
    n=round(t*100)
    return f"{n//360000}:{n//6000%60:02d}:{n//100%60:02d}.{n%100:02d}"
ass = """[Script Info]
ScriptType: v4.00+
PlayResX: 1600
PlayResY: 1200
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,DejaVu Sans,32,&H00282726,&H00282726,&H00EBF0F4,&H00000000,0,0,0,0,100,100,0,0,1,0,0,2,25,25,26,1
Style: Header,DejaVu Sans,25,&H004B2A20,&H004B2A20,&H00EBF0F4,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,8,25,25,17,1
Style: Scope,DejaVu Sans,19,&H005B4942,&H005B4942,&H00EBF0F4,&H00000000,0,0,0,0,100,100,0,0,1,0,0,2,25,25,92,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
ass += f"Dialogue: 0,0:00:00.00,{ts(duration+0.6)},Header,,0,0,0,,TECHGAINT  |  CODEFORGE-AI  |  APPLICATION EXECUTION\n"
ass += f"Dialogue: 0,0:00:00.00,{ts(duration+0.6)},Scope,,0,0,0,,Actual browser + FastAPI  /  Previously executed Harbor fixtures  /  Playback edited for readability\n"
for start,end,line in captions:
    ass += f"Dialogue: 0,{ts(start)},{ts(end)},Caption,,0,0,0,,{line}\n"
Path("captions.ass").write_text(ass)
filters.append("[canvas]ass=captions.ass[v]")
target = out/"TechGaint_CodeForge_AI_Indian_English_Execution.mp4"
run("ffmpeg","-hide_banner","-loglevel","error","-y","-i",str(source),"-i",str(audio),
    "-filter_complex",";".join(filters),"-map","[v]","-map","1:a:0",
    "-af","loudnorm=I=-16:TP=-1.5:LRA=9,apad=pad_dur=0.6",
    "-t",str(duration+0.6),"-c:v","libx264","-preset","fast","-crf","19","-pix_fmt","yuv420p",
    "-c:a","aac","-b:a","160k","-movflags","+faststart",str(target))
run("ffmpeg","-hide_banner","-v","error","-i",str(target),"-f","null","-")
report=probe(target)
assert len(report["streams"]) == 2
assert abs(float(report["format"]["duration"])-duration-0.6)<0.2
(out/"video-verification.json").write_text(json.dumps(report,indent=2))
(out/"SHA256SUMS.txt").write_text(hashlib.sha256(target.read_bytes()).hexdigest()+"  "+target.name+"\n")
shutil.copy("demo-source/integration-report.json",out)
shutil.copy("demo-source/PROVENANCE.txt",out/"SOURCE_PROVENANCE.txt")
(out/"VIDEO_PROVENANCE.txt").write_text("Source: successful recording workflow 47525273032, artifact 15934374417. Real browser and real FastAPI verify previously executed deterministic Harbor integration fixtures. No mocked application actions, no new inference or live generation. Narration: Aman - Crisp & Methodical, male Indian English (en-IN) synthetic voice. Original footage retimed and held for readability. Captions use narration timing. Not an authenticated Azure recording or evidence of official submission readiness.\n")
print("VIDEO_RENDER_AND_DECODE_VERIFIED",target)
