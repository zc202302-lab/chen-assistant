// Device-local pending creates only. Never persist login credentials or fetched notes.
const JournalOutbox = (() => {
  let opened;
  function database(){
    return opened ??= new Promise((resolve,reject)=>{
      const req=indexedDB.open("chen-journal-pending",1);
      req.onupgradeneeded=()=>req.result.createObjectStore("items");
      req.onerror=()=>reject(req.error);
      req.onsuccess=()=>resolve(req.result);
    });
  }
  async function transact(mode,run){
    const db=await database();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction("items",mode);
      const req=run(tx.objectStore("items"));
      tx.oncomplete=()=>resolve(req.result);
      tx.onabort=()=>reject(tx.error);
    });
  }
  async function put(payload){
    try{
      const key=await crypto.subtle.generateKey({name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
      const iv=crypto.getRandomValues(new Uint8Array(12));
      const bytes=new TextEncoder().encode(JSON.stringify(payload));
      const data=await crypto.subtle.encrypt({name:"AES-GCM",iv},key,bytes);
      await transact("readwrite",s=>s.put({key,iv,data,at:Date.now()},payload.uid));
    } catch {throw Error("设备存储不可用，未保存。请保留正文并联网重试");}
  }
  async function read(uid){
    const item=await transact("readonly",s=>s.get(uid));
    if(!item) return;
    const {key,iv,data}=item;
    const bytes=await crypto.subtle.decrypt({name:"AES-GCM",iv},key,data);
    const value=JSON.parse(new TextDecoder().decode(bytes));
    if(value.uid!==uid || value.id!==0) throw Error("待同步数据异常");
    return value;
  }
  return {put,read,keys:()=>transact("readonly",s=>s.getAllKeys()),
    remove:uid=>transact("readwrite",s=>s.delete(uid))};
})();
