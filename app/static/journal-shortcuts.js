(()=>{
  "use strict";
  const $=id=>document.getElementById(id);
  $("endpoint").textContent=location.origin+"/api/quick-notes";
  $("home").textContent=location.origin+"/quick-notes";
  let timer,enabled=false;
  function notice(message){
    clearTimeout(timer);
    $("result").hidden=false;
    $("result").textContent=message;
    timer=setTimeout(()=>$("result").hidden=true,2600);
  }
  function clear(){
    $("auth").textContent="";
    $("secret").hidden=$("again").hidden=true;
  }
  async function manage(action){
    $("issue").disabled=$("revoke").disabled=true;
    try{
      const res=await fetch("/quick-notes",{method:"POST",redirect:"error",cache:"no-store",
        headers:{"Content-Type":"application/json","X-CSRF-Token":$("capture").dataset.csrf},
        body:JSON.stringify({action:"shortcut_"+action})});
      if(!res.ok)throw Error();
      const data=await res.json();
      if(typeof data.enabled!=="boolean")throw Error();
      enabled=data.enabled;
      clear();
      $("state").textContent=enabled?"已启用专用密钥":"尚未启用";
      $("issue").textContent=enabled?"重新生成":"生成专用密钥";
      $("revoke").hidden=!enabled;
      if(data.token){
        $("auth").textContent="Bearer "+data.token;
        $("secret").hidden=$("again").hidden=false;
      }
      $("issue").disabled=$("revoke").disabled=false;
    }catch{
      clear();
      $("state").textContent="暂时无法确认密钥状态，请刷新页面或重新登录。";
    }
  }
  $("issue").onclick=()=>{if(!enabled||confirm("旧密钥将立即失效，需更新手机里的授权值。继续吗？"))manage("issue")};
  $("revoke").onclick=()=>{if(confirm("撤销后原快捷指令将无法保存新笔记。继续吗？"))manage("revoke")};
  for(const button of document.querySelectorAll("[data-copy]"))button.onclick=async()=>{
    const node=$(button.dataset.copy);
    try{await navigator.clipboard.writeText(node.textContent);notice("已复制")}
    catch{const details=node.closest("details");if(details)details.open=true;node.scrollIntoView({block:"center"});notice("请长按文字复制")}
  };
  addEventListener("pagehide",clear);
  addEventListener("pageshow",e=>{if(e.persisted)manage("status")});
  manage("status");
})();