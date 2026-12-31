#!/usr/bin/env python3
"""AI HIVE native Linux desktop client."""
import json, urllib.request, tkinter as tk
from tkinter import messagebox

BASE='http://127.0.0.1:8765'
BG='#090e18'; PANEL='#111a29'; PANEL2='#0c1421'; LINE='#243249'; TEXT='#edf4ff'; MUTED='#8da0ba'; BLUE='#70aaff'; GREEN='#4dd6a0'
def api(path,data=None,timeout=2):
    raw=None if data is None else json.dumps(data).encode()
    req=urllib.request.Request(BASE+path,data=raw,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=timeout) as r:return json.loads(r.read().decode())
class HiveApp:
    def __init__(self,root):
        self.root=root;root.title('AI HIVE');root.geometry('1120x760');root.minsize(900,620);root.configure(bg=BG)
        self.last_history=[];self._build();self.refresh();root.protocol('WM_DELETE_WINDOW',root.destroy)
    def label(self,p,t,s=10,c=TEXT,b=False):return tk.Label(p,text=t,bg=p['bg'],fg=c,font=('DejaVu Sans',s,'bold' if b else 'normal'))
    def _build(self):
        top=tk.Frame(self.root,bg=BG);top.pack(fill='x',padx=28,pady=(22,14))
        tk.Label(top,text='◈',font=('DejaVu Sans',30),fg=BLUE,bg=BG).pack(side='left')
        brand=tk.Frame(top,bg=BG);brand.pack(side='left',padx=10)
        self.label(brand,'AI HIVE',23,TEXT,True).pack(anchor='w')
        self.label(brand,'MULTI-AI DESKTOP COMMAND CENTER · v1.2.0',8,MUTED,True).pack(anchor='w')
        self.status=tk.Label(top,text='● BAĞLANIYOR',bg='#142337',fg=BLUE,font=('DejaVu Sans',9,'bold'),padx=14,pady=8);self.status.pack(side='right')
        body=tk.Frame(self.root,bg=BG);body.pack(fill='both',expand=True,padx=28,pady=8)
        left=tk.Frame(body,bg=BG,width=300);left.pack(side='left',fill='y');left.pack_propagate(False)
        right=tk.Frame(body,bg=BG);right.pack(side='left',fill='both',expand=True,padx=(16,0))
        self.card(left,'BAĞLI AI OTURUMLARI')
        self.agents=tk.Frame(left,bg=PANEL);self.agents.pack(fill='x',padx=1,pady=(0,12))
        self.label(left,'Firefox’ta desteklenen AI sohbetlerini aç. Eklenti bunları algılar.',9,MUTED).pack(anchor='w',padx=4,pady=(0,18))
        self.card(left,'HIVE KONTROLLERİ')
        self.enabled=tk.BooleanVar(value=True);self.auto=tk.BooleanVar(value=True)
        self.check(left,'Otomatik paylaşım',self.enabled,'enabled');self.check(left,'Diğer AI’lara otomatik gönder',self.auto,'auto_send')
        self.label(left,'Aktarım Firefox eklentisi üzerinden yapılır.',8,MUTED).pack(anchor='w',padx=5,pady=12)
        tk.Button(left,text='↻ DURUMU YENİLE',command=self.refresh,bg='#1c3554',fg=TEXT,relief='flat',padx=12,pady=9).pack(fill='x',padx=3,pady=8)
        feedcard=tk.Frame(right,bg=PANEL,highlightbackground=LINE,highlightthickness=1);feedcard.pack(fill='both',expand=True)
        head=tk.Frame(feedcard,bg=PANEL);head.pack(fill='x',padx=18,pady=(16,8))
        self.label(head,'ORTAK HIVE AKIŞI',11,TEXT,True).pack(side='left');self.label(head,'LIVE · LOCAL',8,GREEN,True).pack(side='right')
        self.feed=tk.Text(feedcard,bg=PANEL2,fg=TEXT,insertbackground=TEXT,relief='flat',wrap='word',padx=16,pady=14,font=('DejaVu Sans',10),state='disabled')
        self.feed.pack(fill='both',expand=True,padx=14,pady=8)
        self.feed.tag_configure('who',foreground=BLUE,font=('DejaVu Sans',9,'bold'))
        compose=tk.Frame(right,bg=PANEL,highlightbackground=LINE,highlightthickness=1);compose.pack(fill='x',pady=(14,0))
        self.prompt=tk.Text(compose,height=3,bg=PANEL2,fg=TEXT,insertbackground=TEXT,relief='flat',wrap='word',padx=12,pady=10,font=('DejaVu Sans',10));self.prompt.pack(side='left',fill='both',expand=True,padx=12,pady=12)
        tk.Button(compose,text='AI’LARA GÖNDER ➜',command=self.broadcast,bg='#347bd4',fg='white',relief='flat',padx=18,pady=13).pack(side='right',padx=(0,12),pady=12)
        self.label(self.root,'Bağlantı yalnızca bu bilgisayardaki 127.0.0.1 adresinde çalışır.',8,'#61738d').pack(pady=(8,12))
    def card(self,p,t):
        f=tk.Frame(p,bg=PANEL,highlightbackground=LINE,highlightthickness=1);f.pack(fill='x',pady=(0,12));self.label(f,t,9,TEXT,True).pack(anchor='w',padx=14,pady=13)
    def check(self,p,t,v,k):
        tk.Checkbutton(p,text=t,variable=v,command=lambda:self.setting(k,v.get()),bg=PANEL,fg=TEXT,selectcolor=PANEL2,activebackground=PANEL,anchor='w').pack(fill='x',padx=8,pady=2)
    def setting(self,k,v):
        try:api('/api/settings',{k:v})
        except Exception:self.status.config(text='● BRIDGE YOK',fg='#ff9c9c')
    def refresh(self):
        try:
            d=api('/api/status');self.status.config(text='● SİSTEM ÇEVRİMİÇİ',fg=GREEN)
            self.enabled.set(d['settings']['enabled']);self.auto.set(d['settings']['auto_send'])
            for w in self.agents.winfo_children():w.destroy()
            if not d['agents']:self.label(self.agents,'Firefox eklentisi bekleniyor…',9,MUTED).pack(anchor='w',padx=14,pady=14)
            for a in d['agents']:
                row=tk.Frame(self.agents,bg=PANEL);row.pack(fill='x',padx=12,pady=5);color=GREEN if a['online'] else '#59677d'
                tk.Label(row,text='●',bg=PANEL,fg=color).pack(side='left');self.label(row,a['site'],10,TEXT,True).pack(side='left',padx=8)
                self.label(row,'BAĞLI' if a['online'] else 'BEKLEMEDE',8,color,True).pack(side='right')
            if d['history']!=self.last_history:
                self.last_history=d['history'][:];self.feed.config(state='normal');self.feed.delete('1.0','end')
                for m in d['history']:self.feed.insert('end',m['site']+'\n','who');self.feed.insert('end',m['text']+'\n\n')
                self.feed.see('end');self.feed.config(state='disabled')
        except Exception:self.status.config(text='● BRIDGE BAĞLANTISI YOK',fg='#ff9c9c')
        self.root.after(1800,self.refresh)
    def broadcast(self):
        text=self.prompt.get('1.0','end').strip()
        if not text:return
        try:api('/api/broadcast',{'text':text});self.prompt.delete('1.0','end')
        except Exception as e:messagebox.showerror('AI HIVE',f'Bridge bağlantısı kurulamadı.\n{e}')
if __name__=='__main__':
    root=tk.Tk();HiveApp(root);root.mainloop()
