"use client"
import {useState,useEffect,useRef} from "react"
import type {Note} from "@/db/notes"
import {NotebookText,Star,Archive,ArchiveRestore,Search,Plus,PenLine,Download,PanelLeft,BookOpen,Check,X,Sunrise,FileText,List,ChevronLeft} from "lucide-react"

async function request(op:string,args:object={}){
 const response=await fetch("/api/notes",{method:"POST",headers:{"Content-Type":"application/json","X-Notebook":"1"},body:JSON.stringify({op,...args})})
 if(!response.headers.get("content-type")?.includes("json"))throw Error("请刷新页面并登录")
 const data=await response.json() as any
 if(!response.ok)throw Error(data.error||"请稍后重试")
 return data
}
function inline(s:string){
 return s.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s]+)/g).map((v,i)=>{
 const m=v.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/)
 return m||/^https?:\/\//.test(v)?<a key={i} href={m?m[2]:v} target="_blank" rel="noreferrer">{m?m[1]:v}</a>:v.startsWith("**")?<strong key={i}>{v.slice(2,-2)}</strong>:v
 })
}
function Article({body}:{body:string}){
 const lines=body.split(/\r?\n/),out:React.ReactNode[]=[]
 for(let i=0;i<lines.length;i++){
 const l=lines[i].trim()
 if(l.startsWith("|")&&l.endsWith("|")){
 const rows:string[][]=[]
 while(i<lines.length&&/^\|.*\|$/.test(lines[i].trim())){
 const cells=lines[i++].trim().slice(1,-1).split("|").map(v=>v.trim())
 if(!cells.every(c=>/^:?-{3,}:?$/.test(c)))rows.push(cells)
 }
 i--;out.push(<div className="grid" key={i}><table><tbody>{rows.map((r,k)=><tr key={k}>{r.map((c,j)=>k?<td key={j}>{inline(c)}</td>:<th key={j}>{inline(c)}</th>)}</tr>)}</tbody></table></div>);continue
 }
 if(l.startsWith("```")){const code=[];while(++i<lines.length&&!lines[i].startsWith("```"))code.push(lines[i]);out.push(<pre key={i}>{code.join("\n")}</pre>);continue}
 if(!l)continue
 out.push(/^#{1,2} /.test(l)?<h2 key={i} id={"p"+i}>{inline(l.replace(/^#+ /,""))}</h2>:l.startsWith("### ")?<h3 key={i}>{inline(l.slice(4))}</h3>:<p key={i}>{inline(lines[i].replace(/^[-*] /,"• "))}</p>)
 }
 return <>{out}</>
}
const date=(n:Note)=>new Date(n.updated).toLocaleDateString("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",timeZone:"Asia/Shanghai"})
const empty:Note={id:"",title:"",body:"",updated:0,archived:0,favorite:0,version:0}
export default function Page(){
 const [list,setList]=useState<Note[]>([]),[current,set]=useState<Note|null>(null),[draft,edit]=useState<Note|null>(null),[q,search]=useState(""),[tab,filter]=useState(0),[show,toggle]=useState(true),[msg,say]=useState(""),[busy,lock]=useState(false),[ready,loaded]=useState(false),[toc,menu]=useState(false)
 const view=useRef<HTMLElement>(null),serial=useRef(0)
 async function reload(query=q){
 const t=++serial.current
 const items:Note[]=await request("list",{q:query})
 if(t===serial.current)setList(items)
 return items
 }
 async function run(fn:()=>Promise<void>){
 if(busy)return;lock(true);say("")
 try{await fn()}catch(e){say(e instanceof Error?e.message:"连接失败")}finally{lock(false)}
 }
 function focus(n:Note|null){set(n);menu(false);edit(null);view.current?.scrollTo(0,0);if(innerWidth<800)toggle(false)}
 useEffect(()=>{void run(async()=>{const items=await reload("");const n=items.find(x=>!x.archived);if(n)set(await request("read",{id:n.id}));loaded(true)})},[])
 useEffect(()=>{if(!ready)return;const t=setTimeout(()=>{reload(q).catch(()=>say("请重新搜索"))},240);return()=>clearTimeout(t)},[q,ready])
 useEffect(()=>{if(!draft)return;function warn(e:BeforeUnloadEvent){e.preventDefault();e.returnValue=""}window.addEventListener("beforeunload",warn);return()=>window.removeEventListener("beforeunload",warn)},[draft])
 function leave(){return !draft||confirm("放弃未保存的修改？")}
 async function change(op:string,n:Note){
 const saved:Note=await request(op,n)
 focus(saved);filter(saved.archived?2:0);search("");await reload("");say(op==="archived"?(saved.archived?"已归档":"已恢复"):op==="favorite"?(saved.favorite?"已收藏":"已取消收藏"):"已保存")
 }
 function download(n:Note){
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["# "+n.title+"\n\n"+n.body],{type:"text/markdown;charset=utf-8"}));a.download=n.title+".md";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }
 const visible=list.filter(n=>tab===2?n.archived:!n.archived&&(!tab||n.favorite))
 const sections=current?.body.split("\n").map((line,i)=>({line,i})).filter(x=>/^#{1,2} /.test(x.line))||[]
 return <div className={show?"shell":"shell hide"}>
 <aside>
 <header><Sunrise size={31}/><b>晨的笔记</b><button title="收起列表" onClick={()=>toggle(false)}><PanelLeft/></button></header>
 <button disabled={busy} className="primary new" onClick={()=>{if(leave()){focus(null);edit(empty);say("")}}}><Plus/>新建笔记</button>
 <label className="search"><Search/><input type="search" placeholder="搜索标题或正文" value={q} onChange={e=>search(e.target.value)}/></label>
 <nav>{["全部","收藏","归档"].map((v,i)=><button className={i===tab?"active":""} key={v} onClick={()=>filter(i)}>{[<NotebookText key="all"/>,<Star key="fav"/>,<Archive key="ar"/>][i]}{v}</button>)}</nav>
 <div className="list">
 {visible.map(n=><button disabled={busy} key={n.id} className={"item "+(current?.id===n.id?"selected":"")} onClick={()=>{if(leave())run(async()=>focus(await request("read",{id:n.id})))}}>
 <strong>{!!n.favorite&&<Star size={14} fill="currentColor"/>}{n.title}</strong><span>{n.body.replace(/[#*|]/g,"")}</span><time>{date(n)}</time></button>)}
 {!visible.length&&<div className="empty">{!ready?(msg||"正在打开笔记…"):q?"未找到匹配的笔记":["还没有笔记","还没有收藏","归档为空"][tab]}</div>}
 </div><footer>{visible.length} 篇笔记</footer>
 </aside>
 <main ref={view}>
 <div className="bar"><button className="expand" title="笔记列表" onClick={()=>toggle(true)}><ChevronLeft/>笔记</button>
 <span className="mode"><BookOpen/>{draft?"撰写":current?.archived?"已归档":"阅读"}</span><div className="actions">
 {draft?<><button onClick={()=>{if(leave()){edit(null);if(!current)toggle(true)}}}><X/>取消</button><button disabled={busy} className="primary" onClick={()=>run(()=>change(draft.id?"save":"add",draft))}><Check/>保存</button></>:current&&<>
 {!!sections.length&&<button title="目录" onClick={()=>menu(!toc)}><List/><span>目录</span></button>}
 <button disabled={busy} title={current.favorite?"取消收藏":"收藏"} onClick={()=>run(()=>change("favorite",current))}><Star fill={current.favorite?"#d7a345":"none"}/></button>
 <button title="导出 Markdown" onClick={()=>download(current)}><Download/></button>
 <button disabled={busy} title={current.archived?"恢复":"归档"} onClick={()=>run(()=>change("archived",current))}>{current.archived?<ArchiveRestore/>:<Archive/>}</button>
 {!current.archived&&<button className="outline" onClick={()=>{edit(current);menu(false);say("")}}><PenLine/>编辑</button>}</>}
 </div></div>
 {toc&&<div className="toc">{sections.map(x=><button key={x.i} onClick={()=>{menu(false);document.getElementById("p"+x.i)?.scrollIntoView()}}>{x.line.replace(/^#+ /,"")}</button>)}</div>}
 {msg&&<button role="status" className="message" onClick={()=>say("")}>{msg}<X size={14}/></button>}
 {draft?<article className="editor"><input placeholder="笔记标题" autoFocus maxLength={200} value={draft.title} onChange={e=>edit({...draft,title:e.target.value})}/><textarea placeholder="在这里写下想法，或粘贴一篇文章…" maxLength={400000} value={draft.body} onChange={e=>edit({...draft,body:e.target.value})}/></article>:current?<article><h1>{current.title}</h1><div className="meta"><FileText size={16}/>{date(current)}<i/> {current.body.replace(/\s/g,"").length.toLocaleString()} 字</div><Article body={current.body}/></article>:<div className="empty">{ready?"从列表打开笔记，或新建一篇。":"正在打开笔记…"}</div>}
 </main></div>
}
