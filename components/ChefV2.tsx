"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import styles from "./ChefV2.module.css";

type Claim = {id:string;kind:string;text:string;source:string;review:string;evidence?:string;reason?:string};
type Draft = {id:string;title:string;revision:number;claims:Claim[];alternatives:(Claim & {intent?:string})[]};
type Artifact = {id:string;kind?:string;title:string;revision?:number;summary:string;draft:Draft;synthetic?:boolean};
type Reference = {id:string;snapshot:Artifact};
type Message = {id:string;role:string;text:string;images?:string[];trace_id?:string;at:string;sources?:{title:string;url:string}[]};
type Session = {id:string;title:string;revision:number;summary:string;draft:Draft|null;messages:Message[];references:Reference[];saved:{dish_id:string;draft_revision:number}[];history:unknown[]};
type Job = {id:string;session_id:string;status:string;query:string;candidate?:Artifact;recap?:string;method?:string;error?:string};
type Dish = Artifact & {created_at:string;derived_from:Reference[];stage:string;cook_records?:{text:string;at:string}[]};
type Feedback = {id:string;trace_id:string;rating:"up"|"down";comment:string;revision:number;updated_at:string;prompt_version?:string;status:string};
type ModelCall = {stage:string;model?:string;latency_ms?:number;request?:{instructions?:string;input?:unknown;text?:unknown;declared_output_schema?:unknown};request_source?:string;parsed_output?:unknown;output_text?:string;usage?:unknown;error_info?:{message:string}};
type Trace = {id:string;at:string;session_id:string;status:string;latency_ms?:number;mode:string;prompt_version?:string;observation?:{draft_before:number|null;draft_after:number|null;added:number;removed:number;revised:number;alternatives_added:number;rejected:number;retrieval_queued:boolean};error_info?:{message:string};input?:{text:string};events?:unknown[];result?:{draft:Draft;decisions:{action:string;reason:string;edit:{text:string}}[];reply:string};initial_state?:unknown;model_calls?:ModelCall[];error?:string};
type EvalCase = {id:string;trace_id:string;status:string;rubric:string};
type EvalRun = {id:string;at:string;mode:string;passed:number;total:number;cases:{id:string;passed:boolean;detail:string}[]};
type Workspace = {sessions:Session[];dishes:Dish[];jobs:Job[];traces:Trace[];feedback?:Feedback[];eval_cases:EvalCase[];eval_runs?:EvalRun[];runtime:{mode:string;framework:string;model:string;tracing:boolean;storage:string;offline_preview?:boolean}};
const kindLabels:Record<string,string> = {sensory_target:"想要的味道",ingredient:"食材與角色",technique:"做法",constraint:"保留的限制",decision:"已定方向",open_question:"還想試試"};
const sourceLabels:Record<string,string> = {chef_directive:"你說的",reference:"來自參考",ai_suggestion:"Copilot 提案",tentative:"討論中"};
const stageLabels:Record<string,string> = {Plan:"本輪理解與編輯提案",Review:"Chef 授權審查",Reply:"最終回覆生成",Match:"搜尋候選選擇"};
const nodeLabels:Record<string,string> = {load_context:"組合上下文",plan:"本輪理解與編輯提案",review_and_validate:"審查與驗證",commit:"交易式寫入",respond:"產生最終回覆"};

function FeedbackControl({entry,disabled,onSave}:{entry?:Feedback;disabled:boolean;onSave:(rating:"up"|"down",comment:string,revision:number)=>Promise<boolean>}) {
  const [note,setNote]=useState(entry?.comment||"");
  const [dirty,setDirty]=useState(false);
  const [expanded,setExpanded]=useState(false);
  const [saving,setSaving]=useState(false);
  const [status,setStatus]=useState("");
  useEffect(()=>{if(!dirty)setNote(entry?.comment||"");},[entry?.revision,entry?.comment,dirty]);
  async function save(rating:"up"|"down"){
    setSaving(true);setStatus("");
    try {if(await onSave(rating,note,entry?.revision||0)){setDirty(false);setStatus("已保存測試回饋");setExpanded(true);}else setStatus("尚未保存，請確認錯誤後重試。");}
    finally{setSaving(false);}
  }
  return <div className={styles.feedback}>
    <div className={styles.inlineActions}><span>內測回饋</span><button type="button" aria-label="這輪有幫助" aria-pressed={entry?.rating==="up"} disabled={disabled||saving} onClick={()=>save("up")}>👍</button><button type="button" aria-label="這輪沒有幫助" aria-pressed={entry?.rating==="down"} disabled={disabled||saving} onClick={()=>save("down")}>👎</button><button type="button" onClick={()=>setExpanded(!expanded)}>{expanded?"收起原因":"寫原因"}</button></div>
    {expanded&&<div><label>你的觀察與原因（選填）<textarea aria-label="測試回饋原因" value={note} maxLength={4000} onChange={e=>{setNote(e.target.value);setDirty(true);}} placeholder="例如：我說好之後，仍重複問要不要整理配方。"/></label><button type="button" disabled={disabled||saving||!entry?.rating||!dirty} onClick={()=>entry&&save(entry.rating)}>保存原因</button>{!entry&&<small>先選 👍 或 👎，會一起保存原因。</small>}</div>}
    {entry&&<small>{entry.rating==="up"?"👍 有幫助":"👎 沒有幫助"} · 已記錄，尚未人工整理成 eval</small>}
    {status&&<small role="status">{status}</small>}
  </div>;
}

function Icon({name,size=20}:{name:string;size?:number}) {
  const paths:Record<string,React.ReactNode> = {
    plus:<path d="M12 5v14M5 12h14"/>,send:<><path d="m4 4 17 8-17 8 3-8-3-8Z"/><path d="M7 12h14"/></>,
    book:<><path d="M4 4h6l2 2 2-2h6v15h-6l-2 2-2-2H4Z"/><path d="M12 6v15"/></>,
    leaf:<><path d="M19 4C7 3 3 9 6 15s14 5 13-11Z"/><path d="m5 20 9-11"/></>,
    search:<><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></>,
    image:<><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 16 5-5 5 5 3-3 5 5"/><circle cx="16" cy="8" r="1"/></>,
    inspect:<><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/></>,
    check:<path d="m5 12 4 4L19 6"/>,close:<path d="m6 6 12 12M18 6 6 18"/>,
    chat:<path d="M4 4h16v12H9l-5 4V4Z"/>,clock:<><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]||paths.leaf}</svg>;
}

export default function ChefV2() {
  const [data,setData] = useState<Workspace|null>(null);
  const [active,setActive] = useState<string|null>(null);
  const [view,setView] = useState<"chat"|"kitchen">("chat");
  const [text,setText] = useState("");
  const [images,setImages] = useState<string[]>([]);
  const [web,setWeb] = useState(false);
  const [sending,setSending] = useState(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [toast,setToast] = useState("");
  const [inspect,setInspect] = useState(false);
  const [tab,setTab] = useState("traces");
  const [selectedTrace,setSelectedTrace] = useState<string|null>(null);
  const [traceDetail,setTraceDetail]=useState<Trace|null>(null);
  const [traceError,setTraceError]=useState("");
  const [feedbackFilter,setFeedbackFilter]=useState("all");
  const [dish,setDish] = useState<Dish|null>(null);
  const [draftOpen,setDraftOpen] = useState(true);
  const bottom = useRef<HTMLDivElement>(null);
  const upload = useRef<HTMLInputElement>(null);
  const pending = useRef<{id:string;text:string;session:string;web:boolean;images:string[]}|null>(null);
  const session = data?.sessions.find(s=>s.id===active) || null;
  const draft = session?.draft;
  const jobs = data?.jobs.filter(j=>j.session_id===active && !["accepted","dismissed"].includes(j.status)) || [];
  const lastSaved = draft && session?.saved.some(s=>s.draft_revision===draft.revision);

  const refresh = useCallback(async()=>{
    const response = await fetch("/api/chef-v2/state",{cache:"no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    setData(result);
    return result as Workspace;
  },[]);
  useEffect(()=>{refresh().catch(e=>setError(e.message));const timer=setInterval(()=>refresh().catch(()=>{}),2500);return()=>clearInterval(timer);},[refresh]);
  useEffect(()=>{if(window.innerWidth<650)setDraftOpen(false);},[]);
  useEffect(()=>{const id=new URLSearchParams(window.location.search).get("session");if(id)setActive(id);},[]);
  useEffect(()=>{bottom.current?.scrollIntoView({behavior:"smooth",block:"nearest"});},[session?.messages.length,sending]);
  useEffect(()=>{if(toast){const timer=setTimeout(()=>setToast(""),4500);return()=>clearTimeout(timer);}},[toast]);
  useEffect(()=>{
    if(!inspect||!selectedTrace)return;
    const controller=new AbortController();setTraceDetail(null);setTraceError("");
    fetch(`/api/chef-v2/trace?trace_id=${encodeURIComponent(selectedTrace)}`,{cache:"no-store",signal:controller.signal})
      .then(async response=>{const value=await response.json();if(!response.ok)throw new Error(value.error||"讀取紀錄失敗");return value;})
      .then(value=>setTraceDetail(value)).catch(e=>{if(!controller.signal.aborted)setTraceError(e.message);});
    return()=>controller.abort();
  },[inspect,selectedTrace]);

  async function post(operation:string,body:unknown) {
    const response = await fetch(`/api/chef-v2/${operation}`,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error||"暫時無法完成，請再試一次。");
    return result;
  }
  async function action(type:string, extra:Record<string,unknown>={}) {
    setBusy(true);setError("");
    try {
      const result=await post("action",{type,request_id:crypto.randomUUID(),session_id:session?.id,expected_revision:session?.revision,...extra});
      await refresh();return result;
    } catch(e) {setError(e instanceof Error?e.message:"操作失敗");return null;}
    finally {setBusy(false);}
  }
  async function create() {
    const result=await action("create_session");
    if(result){setActive(result.session_id);setView("chat");setText("");pending.current=null;}
  }
  async function send(value=text) {
    if(sending||(!value.trim()&&!images.length)) return;
    setSending(true);setError("");
    try {
      let id=active;
      if(!id){const created=await post("action",{type:"create_session",request_id:crypto.randomUUID()});id=created.session_id;setActive(id);}
      const previous=pending.current;
      const request=previous && previous.text===value && previous.session===id && previous.web===web && JSON.stringify(previous.images)===JSON.stringify(images)
        ? previous : {id:crypto.randomUUID(),text:value,session:id!,web,images};
      pending.current=request;
      await post("turn",{session_id:id,request_id:request.id,text:value,images,web_search:web});
      pending.current=null;setText("");setImages([]);setWeb(false);await refresh();
    } catch(e){setError(e instanceof Error?e.message:"暫時沒有連上");await refresh().catch(()=>{});}
    finally{setSending(false);}
  }
  async function save() {
    const result=await action("save_dish");
    if(result)setToast(result.already_saved?"這一版已經在料理簿裡。":"已留成新料理。你可以繼續聊，原本保存的版本不會被改掉。");
  }
  async function files(list:FileList|null){
    if(!list)return;
    try {
      const values=await Promise.all(Array.from(list).slice(0,4-images.length).map(file=>new Promise<string>((resolve,reject)=>{
        if(!["image/jpeg","image/png","image/webp"].includes(file.type)||file.size>4_000_000){reject(new Error("請選擇小於 4 MB 的 JPG、PNG 或 WebP。"));return;}
        const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=()=>reject(new Error("照片讀取失敗"));reader.readAsDataURL(file);
      })));
      setImages(old=>[...old,...values]);
    } catch(e){setError((e as Error).message);}
  }
  const trace = traceDetail?.id===selectedTrace?traceDetail:null;
  const feedbackFor=(id:string)=>data?.feedback?.find(f=>f.trace_id===id);
  async function rateTrace(id:string,rating:"up"|"down",comment:string,revision:number){
    return !!(await action("rate_trace",{target_id:id,rating,comment,feedback_revision:revision}));
  }
  async function exportFeedback(){
    try{
      const response=await fetch('/api/chef-v2/feedback-export',{cache:'no-store'});
      if(!response.ok)throw new Error('回饋匯出失敗');
      const blob=new Blob([JSON.stringify(await response.json(),null,2)],{type:'application/json'});
      const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='yujia-feedback-traces.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){setError(e instanceof Error?e.message:'匯出失敗');}
  }

  return <div className={styles.app}>
    <aside className={styles.sidebar}>
      <a className={styles.brand} href="/copilot"><span className={styles.seal}>有</span><span>有家<small>料理與生活，慢慢長成。</small></span></a>
      <button className={styles.newButton} onClick={create} disabled={busy||sending}><Icon name="plus"/> 開一段料理討論</button>
      <div className={styles.nav}>
        <button className={view==="chat"?styles.navActive:""} onClick={()=>setView("chat")}><Icon name="chat"/>料理討論<span>{data?.sessions.length||0}</span></button>
        <button className={view==="kitchen"?styles.navActive:""} onClick={()=>setView("kitchen")}><Icon name="book"/>我的料理簿<span>{data?.dishes.length||0}</span></button>
      </div>
      <div className={styles.sectionLabel}>最近的念頭</div>
      <div className={styles.sessionList}>{data?.sessions.map(s=><button key={s.id} className={active===s.id?styles.sessionActive:""} onClick={()=>{setActive(s.id);setView("chat");}}>
        <span>{s.title}</span><small>{s.draft?`料理草稿 · 第 ${s.draft.revision} 次整理`:"還在慢慢想"}</small>
      </button>)}{!data?.sessions.length&&<p className={styles.muted}>從半句念頭開始就好。</p>}</div>
      <div className={styles.sideBottom}>
        <button onClick={()=>setInspect(true)}><Icon name="inspect"/> 工作台 · 執行與評估</button>
        <a href="/copilot/classic">原版 Copilot ↗</a><a href="/visit">到餐桌看看 ↗</a>
        <div className={styles.statusDot}><i/>{data?.runtime.mode==="openai"?"真實模型已連線":"規則示範模式"}</div>
      </div>
    </aside>

    <main className={styles.main}>
      <header className={styles.header}>
        <div><span className={styles.eyebrow}>SAM’S KITCHEN / CHEF COPILOT</span><h1>{view==="kitchen"?"我的料理簿":session?.title||"今天，想從什麼開始？"}</h1></div>
        <div className={styles.headerTools}><span className={styles.mode}>{data?.runtime.mode==="openai"?"LIVE":"DEMO"} · V2</span><button aria-label="打開工作台" title="執行與評估" onClick={()=>setInspect(true)}><Icon name="inspect"/></button><button aria-label="切換料理草稿" onClick={()=>setDraftOpen(!draftOpen)}><Icon name="book"/></button></div>
      </header>
      <div className={styles.mobileBar}><button disabled={busy||sending} onClick={create}><Icon name="plus" size={15}/>新討論</button><select aria-label="選擇料理討論" value={active||""} onChange={e=>{setActive(e.target.value||null);setView("chat");}}><option value="">料理討論</option>{data?.sessions.map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</select><button onClick={()=>setView(view==="kitchen"?"chat":"kitchen")}><Icon name="book" size={15}/>{view==="kitchen"?"回討論":"料理簿"}</button></div>
      {data?.runtime.offline_preview&&<div className={styles.previewNotice}>離線 UI 回放 · 顯示規則示範產生的合成資料與紀錄。可翻閱料理、執行與評估；新訊息需啟動本機服務。</div>}
      {error&&<div className={styles.error} role="alert">{error}<button aria-label="關閉錯誤" onClick={()=>setError("")}>×</button></div>}
      {view==="kitchen"?<section className={styles.kitchen}>
        <div className={styles.kitchenIntro}><span className={styles.eyebrow}>A REPERTOIRE OF YOUR OWN</span><h2>把想法留下，<br/>慢慢煮成拿手菜。</h2><p>每次保存都是獨立的一版。新的討論可以從它出發，卻不會改掉原作。</p></div>
        <div className={styles.dishGrid}>{data?.dishes.map(d=><button key={d.id} className={styles.dishCard} onClick={()=>setDish(d)}>
          <div className={styles.dishArt}><Icon name="leaf" size={60}/><span>{d.synthetic?"示範料理":"料理草稿"}</span></div>
          <div><small>{d.stage==="signature"?"拿手菜":d.stage==="confident"?"有信心的":"想試的"} · 第 {d.draft.revision} 版</small><h3>{d.title}</h3><p>{d.summary.slice(0,100)}</p><span className={styles.cardLink}>翻開這一頁 ↗</span></div>
        </button>)}</div>
        {!data?.dishes.length&&<button className={styles.secondary} onClick={()=>action("seed_demo")}>加入一份明確標示的示範料理</button>}
      </section>:<div className={`${styles.workspace} ${!draftOpen?styles.noDraft:""}`}>
        <section className={styles.conversation}>
          <div className={styles.messages}>
            {!session?.messages.length&&<div className={styles.welcome}>
              <span className={styles.heroMark}><Icon name="leaf" size={34}/></span><span className={styles.eyebrow}>一個念頭，就能開始</span>
              <h2>不急著成為食譜。<br/>先聊聊，你想煮的。</h2><p>市場看到的食材、上次沒解開的味道，<br/>或只是「今晚想吃點暖的」。我陪你慢慢整理。</p>
              <div className={styles.prompts}>{["想做茴香味噌羊肉，濃郁但清爽，這次不加奶。","幫我找上次的味噌羊肉草稿。","今天市場看到漂亮的茴香，先留個念頭。"].map((p,i)=><button key={p} onClick={()=>setText(p)}><span>0{i+1}</span>{p}<b>↗</b></button>)}</div>
            </div>}
            {session?.references.length? <div className={styles.references}><small>這段討論的參考</small>{session.references.map(r=><div key={r.id}><Icon name="book" size={15}/><details><summary>{r.snapshot.title} · r{r.snapshot.revision}</summary><p>{r.snapshot.summary}</p>{r.snapshot.draft.claims.map(c=><p key={c.id}>{c.text}</p>)}</details><button title="移除參考；已衍生草稿需另外調整" aria-label={`移除參考 ${r.snapshot.title}`} onClick={()=>action("remove_reference",{target_id:r.id})}>×</button></div>)}</div>:null}
            {session?.messages.map(m=><article key={m.id} className={`${styles.message} ${m.role==="chef"?styles.chefMessage:m.role==="system"?styles.systemMessage:""}`}>
              <div className={styles.messageLabel}>{m.role==="chef"?"你":m.role==="system"?"料理簿":"有家 Copilot"}{m.trace_id&&<button onClick={()=>{setSelectedTrace(m.trace_id!);setInspect(true);setTab("traces");}}>查看紀錄 ↗</button>}</div>
              <div className={styles.messageBody}>{m.text}</div>{m.sources?.length?<div className={styles.webSources}>{m.sources.filter(s=>/^https?:\/\//.test(s.url)).map((s,i)=><a key={i} href={s.url} target="_blank" rel="noreferrer">{s.title} ↗</a>)}</div>:null}{m.images?.length?<div className={styles.photoStrip}>{m.images.map((src,i)=><img key={i} src={src} alt={`料理討論照片 ${i+1}`}/>)}</div>:null}
              {m.role==="copilot"&&m.trace_id&&<FeedbackControl entry={feedbackFor(m.trace_id)} disabled={busy} onSave={(rating,note,rev)=>rateTrace(m.trace_id!,rating,note,rev)}/>}
            </article>)}
            {jobs.map(job=><div key={job.id} className={styles.recallCard}>
              <div className={styles.recallLabel}><Icon name="search" size={17}/>{["queued","running"].includes(job.status)?"正在翻翻料理簿…":job.status==="awaiting"?"找到一段以前的方向":"這次搜尋的回話"}</div>
              {job.candidate&&<h3>{job.candidate.title}</h3>}<p>{job.recap||"你可以先接著聊。找到後，由你決定要不要放進這次的討論。"}</p>
              {job.candidate&&<details><summary>看看當時留下了什麼</summary>{job.candidate.draft.claims.map(c=><p key={c.id}>{c.text}</p>)}</details>}
              <div className={styles.inlineActions}>{job.status==="awaiting"&&<button className={styles.primary} disabled={busy} onClick={()=>action("accept_reference",{target_id:job.id})}>對，就是這個 · 作為參考</button>}{["failed","no_match"].includes(job.status)&&<button disabled={busy} onClick={()=>action("retry_job",{target_id:job.id})}>再找一次</button>}<button disabled={busy} onClick={()=>action("dismiss_reference",{target_id:job.id})}>{job.status==="awaiting"?"不是這個":"先放一旁"}</button></div>
            </div>)}
            {sending&&<div className={styles.thinking}><span/><span/><span/>正在接住這個念頭</div>}<div ref={bottom}/>
          </div>
          <div className={styles.composerWrap}>
            {images.length>0&&<div className={styles.photoStrip}>{images.map((src,i)=><button key={i} aria-label={`移除照片 ${i+1}`} onClick={()=>setImages(images.filter((_,j)=>j!==i))}><img src={src} alt="待傳送照片"/>×</button>)}</div>}
            <div className={styles.composer}><textarea aria-label="料理討論訊息" value={text} onChange={e=>setText(e.target.value)} placeholder="想到什麼，先說就好…" maxLength={5000} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send();}}}/>
              <div className={styles.composerTools}><div><button title="加入照片" aria-label="加入照片" disabled={sending} onClick={()=>upload.current?.click()}><Icon name="image"/></button><button className={web?styles.webActive:""} aria-pressed={web} onClick={()=>setWeb(!web)}><Icon name="search" size={16}/>查網路</button><input ref={upload} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={e=>{files(e.target.files);e.target.value="";}}/></div><button className={styles.send} aria-label="送出訊息" disabled={sending||(!text.trim()&&!images.length)} onClick={()=>send()}><Icon name="send" size={19}/></button></div>
            </div><p className={styles.composerNote}>{data?.runtime.mode==="openai"?"草稿隨討論整理，保存由你決定。":"規則示範 · 不呼叫模型、不辨識照片；可體驗草稿、搜尋與保存流程。"}</p>
          </div>
        </section>
        {draftOpen&&<aside className={styles.draftPanel}>
          <div className={styles.draftHeading}><span className={styles.eyebrow}>WORKING DRAFT</span><Icon name="book"/></div>
          <h2>料理草稿</h2><p className={styles.draftSub}>討論中的方向，還不是承諾。</p>
          {!draft?<div className={styles.emptyDraft}><span>稿</span><h3>讓想法先長一會兒。</h3><p>有了料理方向，我會整理在這裡。<br/>你不用先替它想好名字。</p></div>:<>
            <div className={styles.draftTitle}><small>第 {draft.revision} 次整理 <i>·</i> {lastSaved?"已留在料理簿":"有未保存的方向"}</small><h3>{draft.title}</h3></div>
            <div className={styles.claims}>{draft.claims.map(c=><div key={c.id} className={styles.claim}><div><small>{kindLabels[c.kind]||c.kind}</small><span className={c.review==="proposed"?styles.proposed:styles.stated}>{c.review==="reviewed"?"你確認過":sourceLabels[c.source]||"待確認"}</span></div><p>{c.text}</p><div className={styles.claimActions}><button disabled={busy} onClick={()=>{const v=window.prompt("調整這條料理方向",c.text);if(v?.trim())action("edit_claim",{target_id:c.id,text:v.trim()});}}>調整</button>{c.review==="proposed"&&<button disabled={busy} onClick={()=>action("review_claim",{target_id:c.id})}>這樣沒錯 ✓</button>}<details><summary>來源</summary><p>{c.evidence||c.reason||"料理提案，尚未確認。"}</p></details></div></div>)}</div>
            {draft.alternatives.length>0&&<div className={styles.alternatives}><small>還在考慮 · 不覆蓋已定方向</small>{draft.alternatives.map((a,i)=><p key={a.id||i}>{a.text}</p>)}</div>}
            <div className={styles.saveArea}><button className={styles.primary} onClick={save} disabled={busy||sending||lastSaved||!draft.claims.length}><Icon name={lastSaved?"check":"plus"} size={17}/>{lastSaved?"這一版已保存":"留成新料理"}</button><small>保存後可以繼續聊，每一版獨立留下。</small></div>
          </>}
        </aside>}
      </div>}
    </main>

    {inspect&&<div className={styles.overlay} onClick={()=>setInspect(false)}><section className={styles.inspector} onClick={e=>e.stopPropagation()}>
      <header><div><span className={styles.eyebrow}>ENGINEERING WORKBENCH</span><h2>看見每一次決定</h2></div><button aria-label="關閉工作台" onClick={()=>setInspect(false)}><Icon name="close"/></button></header>
      <div className={styles.runtime}><span>{data?.runtime.framework}</span><span>{data?.runtime.storage}</span><span>{data?.runtime.mode==="openai"?data.runtime.model:"規則示範 · 無模型呼叫"}</span><span>LangSmith {data?.runtime.tracing?"已啟用 · 需在平台確認送達":"未連接 · 站內紀錄可用"}</span></div>
      <nav className={styles.tabs}>{[["traces","執行紀錄"],["feedback","測試回饋"],["evals","評估案例"],["architecture","系統與界線"]].map(([id,label])=><button key={id} className={tab===id?styles.tabActive:""} onClick={()=>setTab(id)}>{label}</button>)}</nav>
      <div className={styles.inspectorBody}>{tab==="traces"?<div className={styles.traceLayout}><div className={styles.traceList}>{data?.traces.map(t=><button key={t.id} className={trace?.id===t.id?styles.traceActive:""} onClick={()=>setSelectedTrace(t.id)}><b>{t.status==="completed"?"✓":"!"} {t.input?.text.slice(0,35)||"料理討論"}</b><small>{t.mode} · {((t.latency_ms||0)/1000).toFixed(2)}s · {t.at.slice(11,19)} UTC</small></button>)}{!data?.traces.length&&<p>傳一則訊息，就會留下第一段紀錄。</p>}</div><div className={styles.traceDetail}>{trace?<>
        <h3>{trace.input?.text}</h3><span className={styles.code}>{trace.id} · {trace.prompt_version||"舊版 prompt"}</span>
        <FeedbackControl key={trace.id} entry={feedbackFor(trace.id)} disabled={busy} onSave={(rating,note,rev)=>rateTrace(trace.id,rating,note,rev)}/>
        {trace.error&&<p role="alert">{trace.error_info?.message||trace.error}</p>}
        {trace.observation?<div className={styles.decision}><b>這輪實際做了什麼</b><p>草稿 {trace.observation.draft_before==null?"尚未建立":`r${trace.observation.draft_before}`} → {trace.observation.draft_after==null?"尚未建立":`r${trace.observation.draft_after}`}</p><p>新增 {trace.observation.added} 項 · 修改 {trace.observation.revised} 項 · 移除 {trace.observation.removed} 項</p><p>新增替代方案 {trace.observation.alternatives_added} 項 · 拒絕 {trace.observation.rejected} 項 · {trace.observation.retrieval_queued?"已排入背景搜尋":"未排入背景搜尋"}</p><small>這些數字來自實際前後狀態；完成執行不代表回答品質通過。</small></div>:<p className={styles.muted}>此紀錄尚無新版摘要，可展開下方節點與上下文查看。</p>}
        {trace.result?.reply&&<details><summary>最終回覆</summary><p className={styles.messageBody}>{trace.result.reply}</p></details>}
        <div className={styles.inlineActions}><button className={styles.secondary} disabled={busy} onClick={()=>{const rubric=window.prompt("這段互動的成功條件是什麼？","保留 Chef 的限制；只有明確授權才更新，回覆符合實際套用結果。 ");if(rubric)action("curate_trace",{target_id:trace.id,text:rubric}).then(r=>{if(r){setTab("evals");setToast("已建立待人工審查的本機評估案例。");}});}}>整理成評估案例</button><button onClick={()=>{const blob=new Blob([JSON.stringify({...trace,feedback:feedbackFor(trace.id)||null},null,2)],{type:"application/json"});const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=`${trace.id}.json`;a.click();URL.revokeObjectURL(url);}}>下載紀錄</button></div>
        {trace.result?.decisions.map((d,i)=><div key={i} className={styles.decision}><b>{d.action}</b><p>{d.edit.text}</p><small>{d.reason}</small></div>)}
        <details><summary>這輪收到的上下文</summary><pre>{JSON.stringify(trace.initial_state,null,2)}</pre></details>
        {trace.events?.map((e,i)=><details key={i}><summary>{Object.keys((e as {nodes:object}).nodes||{}).map(k=>`${k} · ${nodeLabels[k]||k}`).join(", ")}</summary><pre>{JSON.stringify(e,null,2)}</pre></details>)}
        <h3>模型呼叫：Prompt、輸入與輸出</h3>
        {trace.model_calls?.map((call,i)=><details key={i}><summary>{i+1}. {stageLabels[call.stage]||call.stage} · {call.model||"模型"} · {((call.latency_ms||0)/1000).toFixed(2)}s</summary>
          {call.request?<><small>{call.request_source}；圖片內容不包含在這份文字紀錄。</small><details><summary>高優先級指令 instructions</summary><pre>{call.request.instructions}</pre></details><details><summary>實際輸入 input（含動態 context）</summary><pre>{JSON.stringify(call.request.input,null,2)}</pre></details><details><summary>輸出契約 schema</summary><pre>{JSON.stringify(call.request.text||call.request.declared_output_schema,null,2)}</pre></details><details><summary>完整請求參數（無憑證）</summary><pre>{JSON.stringify(call.request,null,2)}</pre></details><details><summary>文字回應與解析結果</summary><pre>{call.output_text}</pre><pre>{JSON.stringify(call.parsed_output,null,2)}</pre></details></>:<p>舊紀錄沒有保存完整 prompt，不能事後推定當時的內容。</p>}
          {call.error_info&&<p>{call.error_info.message}</p>}<details><summary>用量與呼叫資訊</summary><pre>{JSON.stringify({...call,request:undefined,output_text:undefined,parsed_output:undefined},null,2)}</pre></details>
        </details>)}
      </>:<p role={traceError?"alert":undefined}>{traceError||(selectedTrace?"正在讀取完整紀錄…":"選一段互動，查看輸入、提案、驗證與實際狀態。")}</p>}</div></div>:tab==="feedback"?<>
        <h3>測試者回饋 · {data?.feedback?.length||0} 輪</h3><p>回饋與原因綁定原始 trace，保留修改歷史；不會送進料理對話或自動當作標準答案。</p>
        <div className={styles.inlineActions}><label>評分 <select aria-label="篩選測試回饋" value={feedbackFilter} onChange={e=>setFeedbackFilter(e.target.value)}><option value="all">全部</option><option value="down">👎 沒有幫助</option><option value="up">👍 有幫助</option></select></label><button onClick={exportFeedback}>匯出全部回饋與 traces</button></div><p className={styles.muted}>匯出包含完整私人文字與 prompt，分享或整理成 eval 前請先審查。</p>
        {[...(data?.feedback||[])].filter(f=>feedbackFilter==="all"||f.rating===feedbackFilter).sort((a,b)=>b.updated_at.localeCompare(a.updated_at)).map(f=><div key={f.id} className={styles.decision}><b>{f.rating==="up"?"👍 有幫助":"👎 沒有幫助"} · {f.prompt_version||"舊版"}</b><p className={styles.messageBody}>{f.comment||"尚未填寫原因"}</p><small>{f.trace_id} · r{f.revision} · 待人工審查</small><button onClick={()=>{setSelectedTrace(f.trace_id);setTab("traces");}}>查看這輪紀錄</button></div>)}
        {!data?.feedback?.length&&<p>在對話回覆下點 👍／👎，就能留下第一筆回饋。</p>}
      </>:tab==="evals"?<>
        <h3>從真實互動留下可重現的問題</h3><p>案例包含當時的草稿、訊息與觀察結果。成功條件要經人工審查；觀察到的答案不是標準答案。</p>
        <div className={styles.inlineActions}><button className={styles.primary} disabled={busy} onClick={()=>action("run_demo_eval").then(r=>{if(r)setToast(`示範評估完成：${r.passed}/${r.total}`);})}>執行流程回歸評估 · 無 API 費用</button></div>
        {data?.eval_runs?.map(run=><div className={styles.evalRun} key={run.id}><h3>{run.passed}/{run.total} <small>{run.mode} · {run.at.slice(0,10)}</small></h3>{run.cases.map(c=><div key={c.id}><span>{c.passed?"✓":"✕"}</span><b>{c.id}</b><small>{c.detail}</small></div>)}</div>)}
        <h3>待整理的案例 · {data?.eval_cases.length||0}</h3>{data?.eval_cases.map(c=><div className={styles.decision} key={c.id}><b>待人工審查</b><p>{c.rubric}</p><small>{c.trace_id}</small></div>)}
        <p className={styles.muted}>流程回歸分數驗證規則與狀態轉移；真實模型的語意品質需要另外跑 live eval。所有資料目前留在本機。</p>
      </>:<div className={styles.architecture}><h3>一個對話流程，清楚的責任邊界。</h3><p>Next.js UI → Python API → LangGraph → SQLite</p><ol><li>讀取最新討論、草稿、已接受參考。</li><li>模型提出回覆方向與逐項編輯。</li><li>審查 Chef 授權、證據與穩定項目 ID。</li><li>交易式提交；舊版本提案最多重跑一次。</li><li>根據實際結果生成回覆。</li></ol><h3>背景回想</h3><p>搜尋工作留在 SQLite，獨立工作執行。結果只作為候選，接受後才進入上下文。真實模式使用快取語意向量；失敗會標記本機文字搜尋 fallback。</p><h3>走向正式產品</h3><p>目前是單一主人的本機 v2。公開使用前還需要登入與角色權限、資料保留及刪除、跨服務部署、負載與故障演練、獨立人工校準的語意評估。</p></div>}</div>
    </section></div>}
    {dish&&<div className={styles.overlay} onClick={()=>setDish(null)}><section className={styles.dishModal} onClick={e=>e.stopPropagation()}><button className={styles.modalClose} aria-label="關閉料理" onClick={()=>setDish(null)}>×</button><span className={styles.eyebrow}>{dish.synthetic?"SYNTHETIC DEMO RECIPE":"SAVED RECIPE SNAPSHOT"}</span><h2>{dish.title}</h2><p>{dish.summary}</p>{dish.draft.claims.map(c=><div className={styles.claim} key={c.id}><small>{kindLabels[c.kind]}</small><p>{c.text}</p></div>)}<h3>實際煮過的觀察</h3>{dish.cook_records?.map((r,i)=><p key={i}>{r.text}</p>)}<div className={styles.inlineActions}><button className={styles.secondary} disabled={busy} onClick={()=>{const note=window.prompt("這次實際煮過後，想留下什麼？");if(note?.trim())action("record_cook",{target_id:dish.id,text:note.trim()}).then(async r=>{if(r){const w=await refresh();setDish(w.dishes.find(d=>d.id===dish.id)||null);}});}}>我煮了 · 留下觀察</button><label className={styles.muted}>料理成熟度 <select aria-label="料理成熟度" value={dish.stage} disabled={busy} onChange={e=>action("set_stage",{target_id:dish.id,text:e.target.value}).then(async r=>{if(r){const w=await refresh();setDish(w.dishes.find(d=>d.id===dish.id)||null);}})}><option value="want_to_try">想試的</option><option value="confident">有信心的</option><option value="signature">拿手菜</option></select></label></div><h3>從哪裡長出來</h3><p>{dish.derived_from.length?dish.derived_from.map(r=>`${r.snapshot.title} · r${r.snapshot.revision}`).join("、"):"從料理討論保存；不是實際試煮紀錄。"}</p><button className={styles.primary} disabled={busy} onClick={async()=>{const created=await action("create_session");if(!created)return;const fresh=await refresh();const s=fresh.sessions.find(x=>x.id===created.session_id)!;const result=await action("attach_dish",{session_id:s.id,expected_revision:s.revision,target_id:dish.id});if(result){setActive(s.id);setView("chat");setDish(null);}}}>以這道菜作為新討論的參考</button></section></div>}
    {toast&&<div className={styles.toast} role="status">{toast}</div>}
  </div>;
}
