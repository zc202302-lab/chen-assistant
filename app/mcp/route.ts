import {service,Problem} from "@/db/notes";
const tools=[
 {name:"save_note",description:"添加到晨的助手笔记中。按用户要求保存完整回答或文章，保留 Markdown 表格、标题、链接。",inputSchema:{type:"object",properties:{title:{type:"string"},body:{type:"string"}},required:["title","body"]},annotations:{destructiveHint:false,openWorldHint:false}},
 {name:"find_notes",description:"在晨的笔记中按标题或正文查找笔记",inputSchema:{type:"object",properties:{q:{type:"string"}}},annotations:{readOnlyHint:true}},
 {name:"read_note",description:"按编号读取晨的笔记原文",inputSchema:{type:"object",properties:{id:{type:"string"}},required:["id"]},annotations:{readOnlyHint:true}}
];
export async function POST(req:Request){
 const {method,params,id}=await req.json() as {method:string,id:string,params:{name:string,arguments:Record<string,string>}};
 const reply=(result:unknown)=>Response.json({jsonrpc:"2.0",id,result});
 if(method==="server/discover")return reply({supportedVersions:["2026-07-28"],capabilities:{tools:{}}});
 if(method==="tools/list")return reply({tools});
 if(method!=="tools/call")return Response.json({jsonrpc:"2.0",id,error:{code:-32601,message:"Unknown method"}});
 const owner=req.headers.get("oai-authenticated-user-id")||"";
 try{
 const op=({save_note:"add",find_notes:"list",read_note:"read"} as Record<string,string>)[params.name];
 if(!owner||!tools.some(t=>t.name===params.name)) throw new Problem("请登录后使用有效工具");
 const a=params.arguments||{};
 const r=await service(owner,op,{title:a.title,body:a.body,q:a.q,id:a.id});
 const data=op==="add"&&r&&!Array.isArray(r)?{id:r.id,title:r.title,saved:true}:r;
 return reply({content:[{type:"text",text:JSON.stringify(data)}]});
 }catch(e){return reply({isError:true,content:[{type:"text",text:e instanceof Problem?e.message:"操作未完成"}]})}
}
