(()=>{
  const area=document.querySelector("textarea"),save=document.querySelector("button"),status=document.querySelector("[role=status]");
  save.onclick=async()=>{
    if(!area.value.trim())return area.focus();
    save.disabled=area.disabled=true;
    try{
      const text=area.value;
      const tags=[...new Set(Array.from(text.matchAll(/(?:^|\s)#([\p{L}\p{N}_.-]+(?:\/[\p{L}\p{N}_.-]+)*)/gu),m=>m[1]))];
      if(text.length>500000 || tags.length>100 || tags.some(t=>t.length>128)) throw Error("请缩短正文或标签");
      await JournalOutbox.put({text,tags,id:0,uid:crypto.randomUUID().replaceAll("-",""),star:false,photo:null});
      area.value="";
      status.textContent="已保存到设备";
      if(navigator.onLine)location.replace("/quick-notes");
    }catch(e){status.textContent=e.message}
    finally{save.disabled=area.disabled=false}
  };
  addEventListener("online",()=>{if(!area.value && !save.disabled)location.replace("/quick-notes")});
  addEventListener("beforeunload",e=>{if(area.value){e.preventDefault();e.returnValue=""}});
})();
