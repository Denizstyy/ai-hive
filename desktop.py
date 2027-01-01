#!/usr/bin/env python3
"""AI HIVE native Linux desktop client."""
import json, urllib.request, tkinter as tk, threading, subprocess, sys, os
from tkinter import ttk
from tkinter import messagebox, filedialog, simpledialog
from datetime import datetime

BASE='http://127.0.0.1:8765'
ROOT_DIR=os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(ROOT_DIR,'VERSION'),encoding='utf-8') as version_file: APP_VERSION=version_file.read().strip()
except OSError: APP_VERSION='1.8.1'
def version_key(value):
    try:return tuple(int(part) for part in value.strip().split('.'))
    except Exception:return (0,)
BG='#090e18'; PANEL='#111a29'; PANEL2='#0c1421'; LINE='#243249'; TEXT='#edf4ff'; MUTED='#8da0ba'; BLUE='#70aaff'; GREEN='#4dd6a0'
def api(path,data=None,timeout=3):
    raw=None if data is None else json.dumps(data).encode()
    req=urllib.request.Request(BASE+path,data=raw,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=timeout) as r:return json.loads(r.read().decode())
class HiveApp:
    def __init__(self,root):
        self.root=root;root.title('AI HIVE');root.tk.call('wm','class',root._w,'AIHive');root.geometry('1180x800');root.minsize(940,650)
        root.configure(bg=BG);self.last_history=[];self.agent_vars={};self.icon_image=None;self.logo_image=None
        self._refresh_job=None
        style=ttk.Style(root);style.theme_use('clam')
        style.configure('Hive.TCheckbutton',background=PANEL,foreground=TEXT,font=('DejaVu Sans',9),padding=5)
        style.map('Hive.TCheckbutton',background=[('active',PANEL)],foreground=[('disabled',MUTED)])
        style.configure('Hive.TRadiobutton',background=PANEL,foreground=TEXT,font=('DejaVu Sans',9),padding=4)
        style.map('Hive.TRadiobutton',background=[('active',PANEL)],foreground=[('selected',BLUE)])
        icon_path=os.path.join(ROOT_DIR,'assets','icon.png')
        if not os.path.isfile(icon_path):
            icon_generator=os.path.join(ROOT_DIR,'tools','generate_icon.py')
            if os.path.isfile(icon_generator):
                try:subprocess.run([sys.executable,icon_generator,'--output',icon_path],check=True,timeout=60,capture_output=True)
                except Exception:pass
        if os.path.isfile(icon_path):
            try:
                self.icon_image=tk.PhotoImage(file=icon_path);root.iconphoto(True,self.icon_image)
                self.logo_image=self.icon_image.subsample(8,8)
            except tk.TclError:pass
        self._build();self.refresh();root.after(2500,self.check_updates)
        root.protocol('WM_DELETE_WINDOW',root.destroy)
    def label(self,p,t,s=10,c=TEXT,b=False,**kw):
        return tk.Label(p,text=t,bg=p['bg'],fg=c,font=('DejaVu Sans',s,'bold' if b else 'normal'),**kw)
    def _build(self):
        top=tk.Frame(self.root,bg=BG);top.pack(fill='x',padx=24,pady=(18,12))
        if self.logo_image: tk.Label(top,image=self.logo_image,bg=BG).pack(side='left')
        else: self.label(top,'⬡',30,BLUE,True).pack(side='left')
        brand=tk.Frame(top,bg=BG);brand.pack(side='left',padx=10)
        self.label(brand,'AI HIVE',22,TEXT,True).pack(anchor='w')
        self.label(brand,f'MULTI-AI COMMAND CENTER · v{APP_VERSION}',8,MUTED,True).pack(anchor='w')
        self.status=tk.Button(top,text='● BAĞLANIYOR',command=self.show_status,bg='#142337',fg=BLUE,
            activebackground='#1b2b42',activeforeground=TEXT,font=('DejaVu Sans',9,'bold'),
            padx=14,pady=8,relief='flat',cursor='hand2');self.status.pack(side='right')
        body=tk.Frame(self.root,bg=BG);body.pack(fill='both',expand=True,padx=24,pady=6)
        left=tk.Frame(body,bg=BG,width=310);left.pack(side='left',fill='y');left.pack_propagate(False)
        right=tk.Frame(body,bg=BG);right.pack(side='left',fill='both',expand=True,padx=(16,0))
        self.card(left,'BAĞLI AI OTURUMLARI')
        self.agents=tk.Frame(left,bg=PANEL);self.agents.pack(fill='x',padx=1,pady=(0,8))
        hint=tk.Frame(left,bg=PANEL2,highlightbackground=LINE,highlightthickness=1)
        hint.pack(fill='x',padx=4,pady=(2,14))
        self.label(hint,'Firefox’ta desteklenen AI sohbetlerini aç. Eklenti, görünür mesajları yerel akışa aktarır.',9,MUTED,
                   wraplength=250,justify='left',anchor='w').pack(fill='x',padx=12,pady=10)
        self.card(left,'HIVE KONTROLLERİ')
        self.enabled=tk.BooleanVar(value=True);self.auto=tk.BooleanVar(value=True)
        self.check(left,'Otomatik paylaşım',self.enabled,'enabled')
        self.check(left,'Diğer AI’lara otomatik gönder',self.auto,'auto_send')
        self.label(left,'Yönlendirme modu',9,MUTED,True).pack(anchor='w',padx=8,pady=(10,3))
        self.mode=tk.StringVar(value='broadcast')
        modebox=tk.Frame(left,bg=PANEL);modebox.pack(fill='x',padx=4)
        for value,title in [('broadcast','Broadcast'),('selected','Seçili AI'),('round_robin','Round-Robin'),('manual','Manuel')]:
            ttk.Radiobutton(modebox,text=title,variable=self.mode,value=value,command=self.save_mode,
                style='Hive.TRadiobutton').pack(fill='x',padx=6)
        limits=tk.Frame(left,bg=PANEL);limits.pack(fill='x',padx=4,pady=(10,4))
        self.label(limits,'Maks. tur',8,MUTED).grid(row=0,column=0,sticky='w',padx=7)
        self.maxturn=tk.IntVar(value=6);tk.Spinbox(limits,from_=1,to=20,width=5,textvariable=self.maxturn,
            command=self.save_limits,bg=PANEL2,fg=TEXT,buttonbackground=PANEL).grid(row=0,column=1,padx=5)
        self.label(limits,'Cooldown sn',8,MUTED).grid(row=1,column=0,sticky='w',padx=7)
        self.cooldown=tk.IntVar(value=4);tk.Spinbox(limits,from_=2,to=10,width=5,textvariable=self.cooldown,
            command=self.save_limits,bg=PANEL2,fg=TEXT,buttonbackground=PANEL).grid(row=1,column=1,padx=5,pady=4)
        tk.Button(left,text='ACİL DURDUR',command=self.emergency_stop,bg='#4a2029',fg='#ffdce1',
            activebackground='#652b37',relief='flat',pady=9,font=('DejaVu Sans',9,'bold')).pack(fill='x',padx=4,pady=(8,5))
        tk.Button(left,text='AYARLARI KAYDET',command=self.save_limits,bg='#1c3554',fg=TEXT,relief='flat',pady=8).pack(fill='x',padx=4,pady=4)
        tk.Button(left,text='↻ DURUMU YENİLE',command=self.refresh,bg=PANEL2,fg=MUTED,
            activebackground='#1a2940',activeforeground=TEXT,relief='flat',pady=8).pack(fill='x',padx=4,pady=4)
        tk.Button(left,text='AKIŞI DIŞA AKTAR',command=self.export,bg='#183b36',fg=TEXT,relief='flat',pady=8).pack(fill='x',padx=4,pady=4)
        self.update_button=tk.Button(left,text='GÜNCELLEME KONTROLÜ',command=self.check_updates,bg='#26364d',fg=TEXT,relief='flat',pady=8)
        self.update_button.pack(fill='x',padx=4,pady=4)
        self.update_info=self.label(left,f'Sürüm: {APP_VERSION}',8,MUTED)
        self.update_info.pack(anchor='w',padx=8,pady=(2,8))
        feedcard=tk.Frame(right,bg=PANEL,highlightbackground=LINE,highlightthickness=1);feedcard.pack(fill='both',expand=True)
        head=tk.Frame(feedcard,bg=PANEL);head.pack(fill='x',padx=18,pady=(14,8))
        self.label(head,'ORTAK HIVE AKIŞI',11,TEXT,True).pack(side='left')
        self.label(head,'LIVE · LOCAL',8,GREEN,True).pack(side='right')
        self.feed=tk.Text(feedcard,bg=PANEL2,fg=TEXT,insertbackground=TEXT,relief='flat',wrap='word',
            padx=16,pady=14,font=('DejaVu Sans',10),state='disabled')
        self.feed.pack(fill='both',expand=True,padx=12,pady=8)
        for tag,color in [('who',BLUE),('user','#e6b86a'),('assistant','#8dc7ff'),('activity','#b99aff')]:
            self.feed.tag_configure(tag,foreground=color,font=('DejaVu Sans',9,'bold'))
        compose=tk.Frame(right,bg=PANEL,highlightbackground=LINE,highlightthickness=1);compose.pack(fill='x',pady=(12,0))
        compose.grid_columnconfigure(0,weight=1)
        self.prompt=tk.Text(compose,height=3,bg=PANEL2,fg=TEXT,insertbackground=TEXT,relief='flat',
            wrap='word',padx=12,pady=10,font=('DejaVu Sans',10))
        self.prompt.grid(row=0,column=0,sticky='nsew',padx=(12,8),pady=12)
        self.prompt.bind('<Control-Return>',lambda _event:(self.broadcast(),'break')[1])
        tk.Button(compose,text='➤  GÖNDER',command=self.broadcast,bg='#347bd4',fg='white',
            activebackground='#2563bd',activeforeground='white',relief='flat',width=14,
            padx=10,pady=13,font=('DejaVu Sans',9,'bold')).grid(row=0,column=1,sticky='e',padx=(4,12),pady=12)
        self.label(compose,'Ctrl + Enter',7,MUTED).grid(row=1,column=0,columnspan=2,sticky='e',padx=16,pady=(0,8))
        self.label(self.root,'Yalnızca bu bilgisayardaki 127.0.0.1 yerel köprüsü kullanılır.',8,'#61738d').pack(pady=(7,10))
    def card(self,p,t):
        f=tk.Frame(p,bg=PANEL,highlightbackground=LINE,highlightthickness=1);f.pack(fill='x',pady=(0,10))
        self.label(f,t,9,TEXT,True).pack(anchor='w',padx=14,pady=12)
    def check(self,p,t,v,k):
        ttk.Checkbutton(p,text=t,variable=v,command=lambda:self.setting(k,v.get()),
            style='Hive.TCheckbutton').pack(fill='x',padx=8,pady=2)
    def setting(self,k,v):
        try:api('/api/settings',{k:v})
        except Exception:self.status.config(text='● BRIDGE YOK',fg='#ff9c9c')
    def save_mode(self):
        try:api('/api/settings',{'mode':self.mode.get()})
        except Exception:pass
    def save_limits(self):
        try:api('/api/settings',{'max_turns':self.maxturn.get(),'cooldown_seconds':self.cooldown.get()})
        except Exception:pass
    def emergency_stop(self):
        try:
            api('/api/settings',{'enabled':False,'auto_send':False})
            self.enabled.set(False);self.auto.set(False)
            messagebox.showinfo('AI HIVE','Otomatik paylaşım ve gönderim durduruldu.')
        except Exception as e:messagebox.showerror('AI HIVE',f'Acil durdurma başarısız: {e}')
    def show_status(self):
        try:
            data=api('/api/status');agents=data.get('agents',[])
            connected=sum(1 for a in agents if a.get('status')=='connected')
            messagebox.showinfo('AI HIVE · Sistem durumu',
                f'Yerel sunucu: 127.0.0.1:8765\\nEklenti oturumu: {len(agents)}\\nBağlı: {connected}\\n'
                f'Beklemede / kopuk: {len(agents)-connected}\\nNot: Bu sürümde gerçek ping ölçümü bulunmuyor.')
        except Exception as e:messagebox.showerror('AI HIVE',f'Bridge durumu alınamadı: {e}')
    def refresh(self):
        if self._refresh_job is not None:
            try:self.root.after_cancel(self._refresh_job)
            except Exception:pass
            self._refresh_job=None
        try:
            d=api('/api/status');self.status.config(text='● SİSTEM ÇEVRİMİÇİ',fg=GREEN)
            self.enabled.set(d['settings']['enabled']);self.auto.set(d['settings']['auto_send'])
            self.mode.set(d['settings'].get('mode','broadcast'));self.maxturn.set(d['settings'].get('max_turns',6))
            self.cooldown.set(int(d['settings'].get('cooldown_seconds',4)))
            for w in self.agents.winfo_children():w.destroy()
            self.agent_vars={}
            if not d['agents']:self.label(self.agents,'Firefox eklentisi bekleniyor…',9,MUTED).pack(anchor='w',padx=14,pady=14)
            for a in d['agents']:
                row=tk.Frame(self.agents,bg=PANEL);row.pack(fill='x',padx=10,pady=5)
                color={'connected':GREEN,'waiting':'#e6b86a','disconnected':'#738096'}.get(a.get('status'),MUTED)
                var=tk.BooleanVar(value=a['id'] in d['settings'].get('selected',[]));self.agent_vars[a['id']]=var
                tk.Checkbutton(row,variable=var,bg=PANEL,selectcolor=PANEL2,activebackground=PANEL,
                    command=self.save_selected).pack(side='left')
                self.label(row,a.get('label',a['site']),9,TEXT,True).pack(side='left',padx=4)
                self.label(row,a.get('role','Genel'),7,MUTED).pack(side='left',padx=3)
                tk.Button(row,text='DÜZENLE',command=lambda agent=a:self.edit_agent(agent),bg=PANEL2,fg=BLUE,relief='flat',font=('DejaVu Sans',7)).pack(side='right',padx=(4,0))
                self.label(row,a.get('status','disconnected').upper(),7,color,True).pack(side='right',padx=3)
            if d['history']!=self.last_history:
                self.last_history=d['history'][:];self.feed.config(state='normal');self.feed.delete('1.0','end')
                for m in d['history']:
                    stamp=datetime.fromtimestamp(m.get('time',0)).strftime('%H:%M:%S')
                    role=m.get('role','activity');name=m.get('site','AI')
                    self.feed.insert('end',f"{name}  ·  {role.upper()}  ·  {stamp}\n",role if role in ('user','assistant') else 'who')
                    self.feed.insert('end',m.get('text','')+'\n\n')
                self.feed.see('end');self.feed.config(state='disabled')
        except Exception:self.status.config(text='● BRIDGE BAĞLANTISI YOK',fg='#ff9c9c')
        self._refresh_job=self.root.after(1800,self.refresh)
    def edit_agent(self,agent):
        label=simpledialog.askstring('AI HIVE','Oturum etiketi:',initialvalue=agent.get('label',agent['site']),parent=self.root)
        if label is None:return
        role=simpledialog.askstring('AI HIVE','Görev / rol:',initialvalue=agent.get('role','Genel'),parent=self.root)
        if role is None:return
        try:
            api('/api/agent/profile',{'id':agent['id'],'label':label,'role':role})
            self.refresh()
        except Exception as e:messagebox.showerror('AI HIVE',str(e))
    def save_selected(self):
        try:api('/api/settings',{'selected':[k for k,v in self.agent_vars.items() if v.get()]})
        except Exception:pass
    def broadcast(self):
        text=self.prompt.get('1.0','end').strip()
        if not text:return
        try:
            result=api('/api/broadcast',{'text':text})
            self.prompt.delete('1.0','end')
            if result.get('recipients',0)==0:messagebox.showinfo('AI HIVE','Bu modda otomatik alıcı yok. Modu veya seçili oturumları kontrol et.')
        except Exception as e:messagebox.showerror('AI HIVE',f'Bridge bağlantısı kurulamadı.\n{e}')
    def check_updates(self):
        self.update_button.config(state='disabled',text='KONTROL EDİLİYOR…')
        def worker():
            try:
                with urllib.request.urlopen('https://raw.githubusercontent.com/Denizstyy/ai-hive/main/VERSION',timeout=12) as r:
                    latest=r.read().decode().strip()
                current=APP_VERSION
                def done():
                    if latest and version_key(latest)>version_key(current):
                        self.update_info.config(text=f'Yeni sürüm mevcut: {latest}',fg=GREEN)
                        self.update_button.config(text='ŞİMDİ GÜNCELLE',state='normal',command=self.apply_update)
                    else:
                        self.update_info.config(text=f'Güncel sürüm: {current}',fg=GREEN)
                        self.update_button.config(text='YENİDEN KONTROL ET',state='normal',command=self.check_updates)
                self.root.after(0,done)
            except Exception:
                def failed():
                    self.update_info.config(text='Güncelleme sunucusuna ulaşılamadı',fg='#ff9c9c')
                    self.update_button.config(text='TEKRAR DENE',state='normal',command=self.check_updates)
                self.root.after(0,failed)
        threading.Thread(target=worker,daemon=True).start()
    def apply_update(self):
        self.update_button.config(state='disabled',text='GÜNCELLENİYOR…')
        def worker():
            try:
                updater=os.path.join(os.path.dirname(os.path.abspath(__file__)),'updater.py')
                proc=subprocess.run([sys.executable,updater],capture_output=True,text=True,timeout=150)
                result=json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else {}
                if proc.returncode!=0 or not result.get('updated'):
                    raise RuntimeError(result.get('error') or 'Güncelleme uygulanamadı')
                self.root.after(0,self.root.destroy)
            except Exception as e:
                err=str(e)
                def failed():
                    self.update_info.config(text=f'Güncelleme başarısız: {err}',fg='#ff9c9c')
                    self.update_button.config(text='TEKRAR DENE',state='normal',command=self.check_updates)
                self.root.after(0,failed)
        threading.Thread(target=worker,daemon=True).start()
    def export(self):
        if not self.last_history:return messagebox.showinfo('AI HIVE','Dışa aktarılacak mesaj yok.')
        path=filedialog.asksaveasfilename(defaultextension='.md',filetypes=[('Markdown','*.md'),('JSON','*.json')])
        if not path:return
        try:
            if path.lower().endswith('.json'):
                with open(path,'w',encoding='utf-8') as f:json.dump(self.last_history,f,ensure_ascii=False,indent=2)
            else:
                with open(path,'w',encoding='utf-8') as f:
                    f.write('# AI HIVE ortak konuşma akışı\n\n')
                    for m in self.last_history:
                        stamp=datetime.fromtimestamp(m.get('time',0)).strftime('%Y-%m-%d %H:%M:%S')
                        f.write(f"## {m.get('site','AI')} — {m.get('role','activity')} — {stamp}\n\n{m.get('text','')}\n\n")
            messagebox.showinfo('AI HIVE','Akış dışa aktarıldı.')
        except Exception as e:messagebox.showerror('AI HIVE',str(e))
if __name__=='__main__':
    root=tk.Tk();HiveApp(root);root.mainloop()
