(() => {
  const host = location.hostname;
  const site = host.includes('claude') ? 'Claude' : host.includes('gemini') ? 'Gemini' : host.includes('perplexity') ? 'Perplexity' : 'ChatGPT';
  const key = 'ai-hive-id-' + site;
  let id = sessionStorage.getItem(key) || (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random());
  sessionStorage.setItem(key,id);
  const turnKey='ai-hive-turn-'+site;
  let turnId=sessionStorage.getItem(turnKey)||crypto.randomUUID();
  sessionStorage.setItem(turnKey,turnId);
  let busy=false;
  const injectedTexts=new Set();
  const request=(path,data={},query={})=>browser.runtime.sendMessage({type:'AI_HIVE_REQUEST',path,data,query});
  const post=async(path,data)=>{try{return await request(path,data)}catch(e){console.error('[AI HIVE] Bridge:',path,e);return null}};
  const register=()=>post('/api/register',{id,site});
  function nodesFor(role){
    if(site==='ChatGPT')return [...document.querySelectorAll('[data-message-author-role="'+(role==='user'?'user':'assistant')+'"]')];
    if(site==='Claude')return role==='user'?[...document.querySelectorAll('[data-testid="user-message"], [data-testid="chat-message"][data-message-author="human"]')]:[...document.querySelectorAll('[data-testid="chat-message-content"]')];
    if(site==='Gemini')return role==='user'?[...document.querySelectorAll('user-query, .query-text, [data-test-id="user-query"]')]:[...document.querySelectorAll('message-content')];
    if(site==='Perplexity')return role==='user'?[...document.querySelectorAll('[data-testid="query"], [data-testid="user-query"]')]:[...document.querySelectorAll('[data-testid="answer"]')];
    return [];
  }
  function hashText(s){let h=2166136261;for(let i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return(h>>>0).toString(16)}
  function scan(){
    for(const role of ['user','assistant'])for(const node of nodesFor(role).slice(-6)){
      const text=(node.innerText||'').trim();
      if(text.length<2||text.startsWith('[AI HIVE'))continue;
      if(injectedTexts.has(text)){injectedTexts.delete(text);continue}
      const marker=role+'|'+text;if(node.dataset.hiveSent===marker)continue;
      if(node.dataset.hiveCandidate!==marker){node.dataset.hiveCandidate=marker;continue}
      node.dataset.hiveSent=marker;
      const event_id=site+'-'+role+'-'+crypto.randomUUID();
      if(role==='user'){turnId=crypto.randomUUID();sessionStorage.setItem(turnKey,turnId)}
      post('/api/response',{id,site,role,text,event_id,turn_id:turnId});
    }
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
    for(const s of sels){const b=document.querySelector(s);if(b&&!b.disabled)return b}return null;
  }
  function fill(el,value){
    el.focus();
    if(el.tagName==='TEXTAREA'||el.tagName==='INPUT'){
      const setter=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value')?.set;
      if(setter)setter.call(el,value);else el.value=value;
      el.dispatchEvent(new Event('input',{bubbles:true}));
    }else{
      el.replaceChildren();const p=document.createElement('p');p.textContent=value;el.appendChild(p);
      el.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:value}));
    }
    injectedTexts.add(value);
  }
  async function poll(){
    if(busy)return;
    const input=composer();
    if(!input)return;
    const draft=input.tagName==='TEXTAREA'||input.tagName==='INPUT'?input.value:input.innerText;
    if((draft||'').trim())return;
    busy=true;
    try{
      const r=await request('/api/poll',{}, {id});
      if(!r.settings?.enabled||!r.settings?.auto_send)return;
      for(const m of (r.messages||[])){
        if(m.turn_id){turnId=m.turn_id;sessionStorage.setItem(turnKey,turnId)}
        const el=composer();if(!el)break;
        const current=el.tagName==='TEXTAREA'||el.tagName==='INPUT'?el.value:el.innerText;
        if((current||'').trim())break;
        fill(el,m.text);
        await new Promise(res=>setTimeout(res,500));
        const b=sendButton();
        if(b)b.click();
        else console.warn('[AI HIVE] Send button not found; message remains in the composer.');
      }
    }catch(e){console.error('[AI HIVE] Poll:',e)}
    finally{busy=false}
  }
  register();setInterval(register,5000);setInterval(scan,1400);setInterval(poll,1600);
  console.info('[AI HIVE] Connector active:',site);
})();