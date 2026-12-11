/* Native selects remain the source of submitted platform IDs. */
(()=>{
  'use strict';
  let opened=null,sequence=0;
  const make=(tag,className,text)=>{
    const el=document.createElement(tag);el.className=className;
    if(text!==undefined)el.textContent=text;
    return el;
  };
  document.querySelectorAll('select[data-picker]').forEach(select=>{
    const label=select.getAttribute('aria-label')||'',multi=select.multiple;
    const root=make('div','filter-picker');root.dataset.name=select.name;
    const toggle=make('button','picker-toggle');toggle.type='button';
    const summary=make('span','picker-summary'),arrow=make('span','picker-arrow');
    arrow.setAttribute('aria-hidden','true');toggle.append(summary,arrow);
    const clear=make('button','picker-clear','×');clear.type='button';clear.setAttribute('aria-label','清空'+label);
    root.append(toggle,clear);select.after(root);select.hidden=true;
    const panel=make('div','picker-panel');panel.hidden=true;panel.id='picker-'+(++sequence);
    toggle.setAttribute('aria-haspopup','listbox');toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-controls',panel.id);
    const searchBox=make('div','picker-search-box'),search=make('input','picker-search');
    search.type='search';search.placeholder='搜索'+label;search.autocomplete='off';search.setAttribute('aria-label','搜索'+label);
    searchBox.append(search);
    const list=make('div','picker-options');list.setAttribute('role','listbox');list.setAttribute('aria-label',label);
    if(multi)list.setAttribute('aria-multiselectable','true');
    const empty=make('div','picker-empty','没有匹配的选项');empty.hidden=true;
    const footer=make('div','picker-footer'),count=make('span','picker-count');
    const reset=make('button','picker-reset','清空'),done=make('button','picker-done','完成');
    reset.type=done.type='button';reset.hidden=Boolean(select.required);footer.hidden=!multi;footer.append(count,reset,done);
    panel.append(searchBox,list,empty,footer);document.body.append(panel);
    const options=[...select.options].filter(o=>!o.disabled).map(option=>{
      const button=make('button','picker-option');button.type='button';button.tabIndex=-1;button.setAttribute('role','option');
      const check=make('span','picker-check');check.setAttribute('aria-hidden','true');
      button.append(check,make('span','picker-option-label',option.textContent.trim()));
      list.append(button);
      button.addEventListener('click',()=>{
        if(multi)option.selected=!option.selected;
        else select.value=option.value;
        select.dispatchEvent(new Event('change',{bubbles:true}));
        if(!multi)close(true);
      });
      button.addEventListener('keydown',event=>{
        if(event.key!=='ArrowDown'&&event.key!=='ArrowUp')return;
        event.preventDefault();const visible=options.filter(o=>!o.button.hidden),index=visible.findIndex(o=>o.button===button);
        visible[(index+(event.key==='ArrowDown'?1:-1)+visible.length)%visible.length]?.button.focus();
      });
      return {option,button,label:option.textContent.trim().toLocaleLowerCase()};
    });
    function render(){
      const selected=options.filter(o=>o.option.selected);
      summary.replaceChildren();
      if(selected.length){
        summary.append(make('span',multi?'picker-chip':'picker-value',selected[0].option.textContent.trim()));
        if(selected.length>1)summary.append(make('span','picker-more','+'+(selected.length-1)));
      }else summary.append(make('span','picker-placeholder',options.length?(select.dataset.placeholder||'全部'):'暂无选项'));
      toggle.disabled=select.disabled||!options.length;
      toggle.setAttribute('aria-label',label+'：'+(selected.map(o=>o.option.textContent.trim()).join('、')||select.dataset.placeholder||'全部'));
      toggle.title=selected.map(o=>o.option.textContent.trim()).join('、');
      root.classList.toggle('has-value',Boolean(selected.length));
      clear.hidden=select.required||!selected.length;count.textContent=multi?'已选择 '+selected.length+' 项':'单选';
      options.forEach(o=>{o.button.setAttribute('aria-selected',String(o.option.selected));});
    }
    function place(){
      if(panel.hidden)return;
      const rect=toggle.getBoundingClientRect(),vw=document.documentElement.clientWidth,vh=window.innerHeight;
      const below=vh-rect.bottom-12,above=rect.top-12,useAbove=below<220&&above>below;
      const space=useAbove?above:below;
      panel.style.width=Math.min(Math.max(rect.width,320),vw-24)+'px';
      list.style.maxHeight=Math.max(80,Math.min(280,space-120))+'px';
      panel.style.left=Math.max(12,Math.min(rect.left,vw-panel.getBoundingClientRect().width-12))+'px';
      const height=panel.getBoundingClientRect().height;
      panel.style.top=Math.max(8,Math.min(useAbove?rect.top-height-6:rect.bottom+6,vh-height-8))+'px';
    }
    function close(focus=false){
      panel.hidden=true;toggle.setAttribute('aria-expanded','false');root.classList.remove('is-open');
      if(opened?.root===root)opened=null;
      if(focus)toggle.focus();
    }
    function filter(){
      const query=search.value.trim().toLocaleLowerCase();
      options.forEach(o=>{o.button.hidden=!o.label.includes(query);});
      empty.hidden=options.some(o=>!o.button.hidden);place();
    }
    function open(){
      if(toggle.disabled)return;
      opened?.close();panel.hidden=false;toggle.setAttribute('aria-expanded','true');root.classList.add('is-open');
      opened={root,panel,close,place};search.value='';filter();search.focus();
    }
    function resetValue(event){
      event.preventDefault();event.stopPropagation();
      if(multi)options.forEach(o=>{o.option.selected=false;});else select.selectedIndex=0;
      select.dispatchEvent(new Event('change',{bubbles:true}));
    }
    toggle.addEventListener('click',()=>panel.hidden?open():close());
    toggle.addEventListener('keydown',event=>{if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();open();}});
    search.addEventListener('input',filter);
    search.addEventListener('keydown',event=>{
      if(event.key==='ArrowDown'||event.key==='Enter'){event.preventDefault();options.find(o=>!o.button.hidden)?.button.focus();}
    });
    panel.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();close(true);}
      if(event.key==='Tab')close(true);
    });
    clear.addEventListener('click',resetValue);reset.addEventListener('click',resetValue);
    done.addEventListener('click',()=>close(true));select.addEventListener('change',render);
    select.form?.addEventListener('reset',()=>setTimeout(()=>{render();close();},0));render();
  });
  document.addEventListener('pointerdown',event=>{
    if(opened&&!opened.root.contains(event.target)&&!opened.panel.contains(event.target))opened.close();
  });
  document.addEventListener('scroll',event=>{if(opened&&!opened.panel.contains(event.target))opened.place();},true);
  window.addEventListener('resize',()=>opened?.place());
})();
