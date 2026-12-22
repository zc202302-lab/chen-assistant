import {env} from "cloudflare:workers";
import first from "./first.json";
export type Note={id:string,title:string,body:string,updated:number,archived:number,favorite:number,version:number};
const fields="id,title,body,updated,archived,favorite,version";
export class Problem extends Error{constructor(message:string,public status=400){super(message)}}
export async function service(owner:string,op:string,p:Partial<Note> & {q?:string}={}){
 if(!owner)throw new Problem("请先登录",401);
 const db=env.DB!;
 const insert="INSERT INTO notes (owner,id,title,body,updated) VALUES (?,?,?,?,?)";
 await db.prepare(insert+" ON CONFLICT(owner,id) DO NOTHING").bind(owner,"first",first.title,first.body,Date.parse("2026-12-21T14:08:00+08:00")).run();
 const id=p.id||"";
 if(op==="list"){
   const q=String(p.q??"").trim().slice(0,200);
   const sql="SELECT id,title,substr(body,1,85) AS body,updated,archived,favorite,version FROM notes WHERE owner=? AND (instr(lower(title),lower(?))>0 OR instr(lower(body),lower(?))>0) ORDER BY updated DESC,id";
   return (await db.prepare(sql).bind(owner,q,q).all<Note>()).results;
 }
 if(op==="read"){
   const n=await db.prepare("SELECT "+fields+" FROM notes WHERE owner=? AND id=?").bind(owner,id).first<Note>();
   if(!n) throw new Problem("笔记不存在",404);
   return n;
 }
 if(op==="add"||op==="save"){
   const title=String(p.title??"").trim(),body=String(p.body??"").trim();
   if(!title||!body||title.length>200||body.length>400000) throw new Problem("请填写标题和正文，标题限 200 字，正文限 40 万字");
   if(op==="add"){
     const same=await db.prepare("SELECT "+fields+" FROM notes WHERE owner=? AND title=? AND body=? AND archived=0 LIMIT 1").bind(owner,title,body).first<Note>();
     if(same)return same;
     return await db.prepare(insert+" RETURNING "+fields).bind(owner,crypto.randomUUID(),title,body,Date.now()).first<Note>();
   }
   const saved=await db.prepare("UPDATE notes SET title=?,body=?,updated=?,version=version+1 WHERE owner=? AND id=? AND version=? RETURNING "+fields).bind(title,body,Date.now(),owner,id,p.version??0).first<Note>();
   if(saved)return saved;
 }else if(op==="archived"||op==="favorite"){
   const saved=await db.prepare("UPDATE notes SET "+op+"=1-"+op+",version=version+1 WHERE owner=? AND id=? AND version=? RETURNING "+fields).bind(owner,id,p.version??0).first<Note>();
   if(saved)return saved;
 }else throw new Problem("不支持的操作");
 throw new Problem("笔记已在其他窗口更新，请复制草稿并刷新。",409);
}
