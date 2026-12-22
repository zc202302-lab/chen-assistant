import {service,Problem} from "@/db/notes";
import {getChatGPTUser} from "@/app/chatgpt-auth";
export async function POST(req:Request){
 const u=await getChatGPTUser();
 if(!u)return Response.json({error:"请重新登录"},{status:401});
 if(req.headers.get("x-notebook")!=="1"||req.headers.get("sec-fetch-site")==="cross-site")return new Response(null,{status:403});
 try{
 const p=await req.json() as {op:string} & Partial<import("@/db/notes").Note>;
 return Response.json(await service(u.userId,p.op,p),{headers:{"Cache-Control":"private, no-store"}});
 }catch(e){return Response.json({error:e instanceof Problem?e.message:"操作未完成，请稍后重试"},{status:e instanceof Problem?e.status:500})}
}
