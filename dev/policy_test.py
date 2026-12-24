"""Conversion rules, disk-full handling and interrupted writes, with a fast stand-in voice."""
import sys,os,tempfile,time,types,json,shutil,errno
from pathlib import Path
D=Path(tempfile.mkdtemp()); os.environ.update(PDA_DATA=str(D),PDA_BUSY_PERCENT="1000",PDA_MIN_FREE_MB="1")
sys.dont_write_bytecode=True; sys.path.insert(0,sys.argv[1])
import numpy as np, library as L, speech
fails=0
def check(c,m):
    global fails; print("PASS" if c else "FAIL",m,flush=True); fails+=not c
made=[]
class Fake:
    ready=True;error=None;speed=5.0
    def synth(self,t,v,listener=False):
        made.append(t); return np.full(2400,.01,dtype=np.float32)
def book(name,n): # each sentence is 90 characters = 6 s
    return L.add_built({"title":name,"file":name,"sentences":[f"{name} {i} ".ljust(89,"x") for i in range(n)],
      "paragraphs":[{"type":"p","ids":[i]} for i in range(n)],"chapters":[{"title":"A","start":0},{"title":"B","start":n//2}]},name.encode())
def idle(t=60):
    e=time.time()+t
    while time.time()<e:
        time.sleep(.15)
        if L.CONVERTER.current is None and not L.CONVERTER._event.is_set(): time.sleep(.3); 
        if L.CONVERTER.current is None and not L.CONVERTER._event.is_set(): return True
    return False
L.setup(); short=book("short",500); long=book("long",3000); L.CONVERTER.start(Fake()); check(idle(),"goes idle by itself")
c=lambda d:L.converted(d,L.doc_voice(d))
check(len(c(short))==500,"short document converted completely")
check(c(long)==set(range(300)),f"long book: 30 minutes ahead only ({len(c(long))} of 3000)")
L.update_state(long,pos=1000,moved=time.time()); L.CONVERTER.wake(); idle()
check(c(long)==set(range(300))|set(range(1000,1300)),"follows the listener after a jump")
L.request_convert(long,1); idle(); check(set(range(1500,3000))<=c(long) and 500 not in c(long),"one chapter on request")
check(L.request_progress(long) is None,"request finished"); L.request_convert(long,None); time.sleep(.3)
check(L.request_progress(long)["whole"],"whole book on request, in progress"); L.cancel_convert(long); time.sleep(.3); n=len(c(long)); time.sleep(.7)
check(len(c(long))==n<3000 and L.request_progress(long) is None,f"stop keeps what's done ({n})")
L.request_convert(long,None); idle(); check(len(c(long))==3000,"whole book finished after asking again")
t=time.time()
while not (r:=L.prepare_export(long))["ready"]: time.sleep(.05)
p,name=L.export_mp3(long); check(p.stat().st_size>1e5 and name=="long.mp3",f"MP3 prepared in {time.time()-t:.1f}s")
os.utime(p,(1,1)); L.prepare_export(short,0); time.sleep(1.5); check(not p.exists(),"old MP3 cleared")
# disk nearly full
real=shutil.disk_usage; L.shutil.disk_usage=lambda p:types.SimpleNamespace(free=0)
b2=book("later",400); time.sleep(1); k=len(made); time.sleep(2)
check(len(made)==k and L.CONVERTER.status()["waiting"]=="disk","disk nearly full: conversion waits, no wasted work")
check(len(L.sentence_mp3(Fake(),b2,"af_heart",5))>100 and 5 not in c(b2),"disk nearly full: listening still works")
try:
    for _ in range(40):
        L.prepare_export(long,0); time.sleep(.1)
    check(False,"export error")
except ValueError as e: check("disk is nearly full" in str(e),"disk nearly full: MP3 says so")
L.shutil.disk_usage=real; L.CONVERTER.wake(); time.sleep(1.5); check(idle() and len(c(b2))==min(400,400),"carries on once there's space")
# failing sentence
class Bad(Fake):
    def synth(self,t,v,listener=False):
        if " 3 " in t: raise RuntimeError("test failure")
        return super().synth(t,v)
L.CONVERTER.speaker=Bad(); b3=book("bad",50); time.sleep(4); idle(); check(len(c(b3))==49,"one failing sentence doesn't stop the rest")
L.CONVERTER.speaker=Fake()
# leftovers from a power cut
a=L.audio_dir(b3,"af_heart"); (a/"7.mp3").write_bytes(b""); (a/"9.mp3.1.tmp").write_bytes(b"x"); (L.TRASH/"z").mkdir(); L._done.clear(); L.setup(); 
check(not(a/"7.mp3").exists() and not list(a.glob("*.tmp")) and not L.TRASH.joinpath("z").exists(),"power-cut leftovers cleared")
L.CONVERTER.wake(); time.sleep(1); check(7 in c(b3),"empty audio made again")
L.update_state(long,opened=time.time()); L.delete_doc(long); check(long not in [x["id"] for x in L.library_list()] and not list(L.TRASH.iterdir()),"delete")
shutil.rmtree(D); print("fails",fails)
