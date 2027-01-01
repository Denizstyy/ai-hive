#!/usr/bin/env python3
"""AI HIVE self-updater for Linux installs."""
import io, os, sys, json, tarfile, shutil, tempfile, urllib.request, subprocess, time
REPO="Denizstyy/ai-hive"
BRANCH="main"
INSTALL=os.path.expanduser("~/.local/share/ai-hive")
VERSION_URL=f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/VERSION"
ARCHIVE_URL=f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.tar.gz"

def fetch(url, timeout=25):
    req=urllib.request.Request(url,headers={"User-Agent":"AI-HIVE-Updater/1.0"})
    with urllib.request.urlopen(req,timeout=timeout) as response:
        return response.read()

def latest_version():
    return fetch(VERSION_URL).decode("utf-8").strip()

def current_version():
    try:
        with open(os.path.join(INSTALL,"VERSION"),encoding="utf-8") as f:return f.read().strip()
    except OSError:return "0.0.0"

def version_tuple(v):
    try:return tuple(int(x) for x in v.strip().split("."))
    except Exception:return (0,)

def apply_update():
    latest=latest_version()
    current=current_version()
    if version_tuple(latest)<=version_tuple(current):
        return {"updated":False,"current":current,"latest":latest}
    os.makedirs(INSTALL,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ai-hive-update-") as tmp:
        archive=fetch(ARCHIVE_URL,timeout=60)
        with tarfile.open(fileobj=io.BytesIO(archive),mode="r:gz") as tf:
            members=tf.getmembers()
            root=members[0].name.split("/")[0] if members else ""
            if not root:raise RuntimeError("Boş güncelleme arşivi")
            for member in members:
                target=os.path.realpath(os.path.join(tmp,member.name))
                if not target.startswith(os.path.realpath(tmp)+os.sep):
                    raise RuntimeError("Güvensiz arşiv yolu reddedildi")
                if member.issym() or member.islnk():
                    raise RuntimeError("Arşiv bağlantı dosyası içeriyor")
            tf.extractall(tmp)
        source=os.path.join(tmp,root)
        with open(os.path.join(source,"VERSION"),encoding="utf-8") as f:
            archive_version=f.read().strip()
        if archive_version!=latest:raise RuntimeError("Sürüm doğrulaması başarısız")
        for name in os.listdir(source):
            src=os.path.join(source,name); dst=os.path.join(INSTALL,name)
            if os.path.isdir(src):
                if os.path.exists(dst):shutil.rmtree(dst)
                shutil.copytree(src,dst)
            else:shutil.copy2(src,dst)
    icon_script=os.path.join(INSTALL,"tools","generate_icon.py")
    if os.path.isfile(icon_script):
        subprocess.run([sys.executable,icon_script,"--output",os.path.join(INSTALL,"assets","icon.png")],check=True,timeout=60)
    # Restart only the bridge process owned by this installation.
    pidfile=os.path.join(os.environ.get("XDG_RUNTIME_DIR","/tmp"),"ai-hive-bridge.pid")
    try:
        pid=int(open(pidfile).read().strip())
        cmd=open(f"/proc/{pid}/cmdline","rb").read().replace(b"\0",b" ").decode(errors="ignore")
        if os.path.join(INSTALL,"bridge/server.py") in cmd:
            os.kill(pid,15)
            time.sleep(.35)
    except Exception:pass
    env=os.environ.copy()
    cache=os.path.expanduser("~/.cache/ai-hive")
    os.makedirs(cache,exist_ok=True)
    log=open(os.path.join(cache,"bridge.log"),"a")
    bridge=subprocess.Popen([sys.executable,os.path.join(INSTALL,"bridge/server.py")],
        cwd=INSTALL,stdout=log,
        stderr=subprocess.STDOUT,start_new_session=True,env=env)
    with open(pidfile,"w") as f:f.write(str(bridge.pid))
    time.sleep(.5)
    subprocess.Popen([sys.executable,os.path.join(INSTALL,"desktop.py")],
        cwd=INSTALL,start_new_session=True,env=env)
    return {"updated":True,"previous":current,"latest":latest}

if __name__=="__main__":
    try: print(json.dumps(apply_update()))
    except Exception as exc:
        print(json.dumps({"updated":False,"error":str(exc)}))
        sys.exit(1)
