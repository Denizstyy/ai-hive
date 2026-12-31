(() => {
  const host = location.hostname;
  const site = host.includes('claude') ? 'Claude' : host.includes('gemini') ? 'Gemini' : host.includes('perplexity') ? 'Perplexity' : 'ChatGPT';
  const key = 'ai-hive-id-' + site;
  let id = sessionStorage.getItem(key) || (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random());
  sessionStorage.setItem(key,id);
  let lastText = '', lastSentAt = 0, busy = false;
  const request = (path,data={},query={}) => browser.runtime.sendMessage({type:'AI_HIVE_REQUEST',path,data,query});
  const post = async (path,data) => {
    try { return await request(path,data); }
    catch(e) { console.error('[AI HIVE] Bridge bağlantı hatası:',path,e); return null; }
  };
  const register = () => post('/api/register',{id,site});
  const responseNodes = () => {
    if(site==='ChatGPT') return [...document.querySelectorAll('[data-message-author-role="assistant"]')];
    if(site==='Claude') return [...document.querySelectorAll('[data-testid="chat-message-content"]')].filter(x=>x.innerText?.trim());
    if(site==='Gemini') return [...document.querySelectorAll('message-content')];
    if(site==='Perplexity') return [...document.querySelectorAll('[data-testid="answer"]')];
    return [];
  };
  function scan(){
    const nodes=responseNodes(); if(!nodes.length)return;
    const node=nodes[nodes.length-1]; const text=(node.innerText||'').trim();
    if(text.length<35 || text===lastText || Date.now()-lastSentAt<2500)return;
    if(node.dataset.hiveCandidate!==text){node.dataset.hiveCandidate=text;return;}
    lastText=text;lastSentAt=Date.now();post('/api/response',{id,site,text});
  }
  function composer(){
    if(site==='ChatGPT')return document.querySelector('#prompt-textarea');
    if(site==='Claude')return document.querySelector('[contenteditable="true"].ProseMirror, [contenteditable="true"][data-placeholder]');
    if(site==='Gemini')return document.querySelector('rich-textarea [contenteditable="true"], [contenteditable="true"]');
    if(site==='Perplexity')return document.querySelector('textarea, [contenteditable="true"]');
    return null;
  }
  function sendButton(){
    const sels=site==='ChatGPT'?['button[data-testid="send-button"]']:site==='Claude'?['button[aria-label*="Send"]','button[aria-label*="Gönder"]']:site==='Gemini'?['button[aria-label*="Send"]','button[aria-label*="Gönder"]']:['button[aria-label*="Submit"]','button[aria-label*="Send"]'];
    for(const s of sels){const b=document.querySelector(s);if(b&&!b.disabled)return b;}return null;
  }
  function fill(el,value){
    el.focus();
    if(el.tagName==='TEXTAREA'||el.tagName==='INPUT'){
      const setter=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value')?.set; if(setter)setter.call(el,value);else el.value=value;
      el.dispatchEvent(new Event('input',{bubbles:true}));
    }else{
      el.replaceChildren(); const p=document.createElement('p');p.textContent=value;el.appendChild(p);el.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:value}));
    }
  }
  async function poll(){
    if(busy)return;busy=true;
    try{
      const r=await request('/api/poll',{}, {id});
      for(const m of (r.messages||[])){
        const el=composer();if(!el)continue;
        fill(el,m.text);
        await new Promise(res=>setTimeout(res,450));
        if(r.settings?.enabled && r.settings?.auto_send){const b=sendButton();if(b)b.click();}
      }
    }catch(e){console.error('[AI HIVE] Poll hatası:',e);}
    finally{busy=false;}
  }
  register();setInterval(register,5000);setInterval(scan,1800);setInterval(poll,1600);
  console.info('[AI HIVE] Connector active for',site);
})();
