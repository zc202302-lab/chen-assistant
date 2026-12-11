"""Mirror the platform's own filter values; never invent server dictionary IDs."""
import copy
import tkinter as tk
from tkinter import ttk
from datetime import date

FIELDS = {'deptCodes':'辖区/门店','jobId':'岗位','ruleClassId':'规则分类',
          'checkRuleIds':'质检规则','deviceTypeList':'设备型号','deptTypeIds':'门店分类','deptLevelIds':'门店等级'}
FIND = """() => {
 const queue=[document.getElementById('app')?.__vue__]; const seen=new Set();
 while(queue.length){const v=queue.shift(); if(!v||seen.has(v))continue;seen.add(v);
 if(v.searchForm && v.tableOption?.column?.some(c=>c.prop==='checkRuleIds') && typeof v.getList==='function')return v;
 queue.push(...(v.$children||[]));} throw new Error('质检筛选组件尚未就绪');
}"""

def read_filters(page):
    return page.evaluate("""() => {const v=(FIND)();
      const fields={};
      const flatten=(items,props={},prefix='')=>(Array.isArray(items)?items:[]).flatMap(item=>{
        const label=item[props.label||'label']??item.name??item.deptName??item.label;
        const value=item[props.value||'value']??item.id??item.deptCode??item.value;
        const name=prefix+String(label??'');
        return [...(label!=null&&value!=null?[{label:name,value}]:[]),...flatten(item[props.children||'children'],props,name+' / ')];});
      for(const prop of Object.keys(FIELDS)){
        const c=v.tableOption.column.find(c=>c.prop===prop)||{};
        let raw=(Array.isArray(c.dicData)&&c.dicData.length)?c.dicData:(v.$refs.crud?.DIC?.[prop]||[]);
        if(prop==='checkRuleIds') raw=v.inspectionRuleDic?.length?v.inspectionRuleDic:raw;
        if(prop==='deptTypeIds') raw=v.deptTypeOptions||raw;
        if(prop==='deptCodes'){
          const q=[v.$refs.treeselect];const seen=new Set();
          while(q.length){const x=q.shift();if(!x||seen.has(x))continue;seen.add(x);
            const options=x.options||x.$props?.options||x.treeData;
            if(Array.isArray(options)&&options.length){raw=options;break;}q.push(...(x.$children||[]));}
        }
        const options=flatten(raw,c.props||{});
        fields[prop]={label:c.label||FIELDS[prop],multiple:prop!=='jobId'&&prop!=='ruleClassId',options};
      }
      const keywordInput=[...document.querySelectorAll('input[placeholder]')].find(input=>input.placeholder.includes('质检编号')&&input.placeholder.includes('员工'));
      return {values:JSON.parse(JSON.stringify(v.searchForm)),fields,keyword_placeholder:keywordInput?.placeholder||''};
    }""".replace('FIND',FIND).replace('FIELDS',str(FIELDS).replace("'",'"')))

def apply_filters(page, values):
    allowed=set(FIELDS)|{'recordDate','keyword','deptTypeIdsList'}
    if set(values)-allowed:
        raise ValueError('包含不支持的平台筛选字段。')
    return page.evaluate("""async values=>{const v=(FIND)();
      for(const [key,value] of Object.entries(values)) v.$set(v.searchForm,key,value);
      await v.$nextTick();return JSON.parse(JSON.stringify(v.searchForm));
    }""".replace('FIND',FIND),values)

def prepare_filters(page, values):
    apply_filters(page,{**values,'checkRuleIds':[]})
    refresh_dictionaries(page)
    latest=read_filters(page)
    valid={str(o['value']) for o in latest['fields']['checkRuleIds']['options']}
    if any(str(value) not in valid for value in values.get('checkRuleIds',[])):
        raise ValueError('日期或门店改变后，所选质检规则已不适用，请同步筛选选项后重新选择。')
    return apply_filters(page, values)

def refresh_dictionaries(page):
    # The site's method is debounced; awaiting it alone finishes before its HTTP
    # request. Wait for the matching response, then its Vue render cycle.
    with page.expect_response(lambda r:'/reqvoice/checkRuleListByAuth' in r.url and r.request.method=='POST',timeout=45000) as pending:
        page.evaluate("""()=>{const v=(FIND)();v.getCheckRuleList();}""".replace('FIND',FIND))
    response=pending.value
    response.finished()
    if response.status!=200 or response.json().get('code')!=200:
        raise RuntimeError('平台质检规则选项同步失败。')
    page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')

class FilterPanel(ttk.LabelFrame):
    def __init__(self,parent,on_search=None):
        super().__init__(parent,text='查询条件',padding=6)
        self.schema=None
        self.values={}
        self.labels={}
        self.start=tk.StringVar(value=date.today().isoformat())
        self.end=tk.StringVar(value=date.today().isoformat())
        self.keyword=tk.StringVar()
        ttk.Label(self,text='开始日期').grid(row=0,column=0)
        ttk.Entry(self,textvariable=self.start,width=12).grid(row=0,column=1)
        ttk.Label(self,text='结束日期').grid(row=0,column=2)
        ttk.Entry(self,textvariable=self.end,width=12).grid(row=0,column=3)
        for index,(prop,label) in enumerate(FIELDS.items()):
            variable=tk.StringVar(value='全部')
            self.labels[prop]=variable
            col=(index%4)*2;row=1+index//4
            ttk.Label(self,text=label).grid(row=row,column=col,pady=3)
            ttk.Button(self,textvariable=variable,width=16,command=lambda p=prop:self.choose(p)).grid(row=row,column=col+1,padx=3)
        ttk.Label(self,text='手动搜索').grid(row=0,column=4)
        self.keyword_entry=ttk.Entry(self,textvariable=self.keyword,width=22)
        self.keyword_entry.grid(row=0,column=5,sticky='ew',padx=3)
        ttk.Button(self,text='清空',width=5,command=lambda:self.keyword.set('')).grid(row=0,column=6,sticky='w')
        if on_search:self.keyword_entry.bind('<Return>',lambda event:on_search())

    def load(self,schema):
        self.schema=schema
        self.values=copy.deepcopy(schema['values'])
        dates=self.values.get('recordDate') or []
        if isinstance(dates,str):dates=dates.split(',')
        if len(dates)==2:self.start.set(dates[0]);self.end.set(dates[1])
        self.keyword.set(self.values.get('keyword') or '')
        for prop in FIELDS:self.update_label(prop)

    def selected(self,prop):
        values=self.values.get('deptTypeIdsList',{}).get('values',[]) if prop=='deptTypeIds' else self.values.get(prop)
        if prop=='deptCodes':return [x.get('deptCode') for x in values or []]
        return values if isinstance(values,list) else ([] if values is None else [values])

    def update_label(self,prop):
        selected={str(x) for x in self.selected(prop)}
        names=[o['label'] for o in self.schema['fields'][prop]['options'] if str(o['value']) in selected]
        self.labels[prop].set('、'.join(names) if names else ('已选'+str(len(selected))+'项' if selected else '全部'))

    def choose(self,prop):
        if not self.schema:return
        definition=self.schema['fields'][prop]
        popup=tk.Toplevel(self);popup.title(FIELDS[prop]);popup.transient(self.winfo_toplevel())
        search=tk.StringVar();ttk.Entry(popup,textvariable=search,width=50).pack(fill='x',padx=8,pady=6)
        box=tk.Listbox(popup,selectmode='extended' if definition['multiple'] else 'browse',exportselection=False,width=65,height=18)
        box.pack(fill='both',expand=True,padx=8)
        options=definition['options']; visible=[]
        selected={str(x) for x in self.selected(prop)}
        def render(*_):
            visible[:]=[o for o in options if search.get().strip().casefold() in o['label'].casefold()]
            box.delete(0,'end')
            for i,o in enumerate(visible):
                box.insert('end',o['label'])
                if str(o['value']) in selected:box.selection_set(i)
        search.trace_add('write',render);render()
        def remember(_=None):
            selected.difference_update(str(o['value']) for o in visible)
            selected.update(str(visible[i]['value']) for i in box.curselection())
        box.bind('<<ListboxSelect>>',remember)
        def save():
            remember()
            current=[o for o in options if str(o['value']) in selected]
            vals=[o['value'] for o in current]
            if prop=='deptCodes':self.values[prop]=[{'deptCode':o['value'],'deptName':o['label']} for o in current]
            elif prop=='deptTypeIds':self.values['deptTypeIdsList']={'values':vals,'logic':'any'}
            else:self.values[prop]=vals if definition['multiple'] else (vals[0] if vals else None)
            self.update_label(prop);popup.destroy()
        ttk.Button(popup,text='确定',command=save).pack(pady=8)
        popup.update_idletasks()
        popup.geometry(f'+{max(0,self.winfo_rootx()+80)}+{max(0,self.winfo_rooty()+30)}')

    def get(self):
        if not self.schema:raise ValueError('请先点击平台登录，登录后同步平台筛选选项。')
        start=date.fromisoformat(self.start.get());end=date.fromisoformat(self.end.get())
        if start>end:raise ValueError('开始日期不能晚于结束日期。')
        result={k:copy.deepcopy(v) for k,v in self.values.items() if k in set(FIELDS)|{'deptTypeIdsList'}}
        result.update(recordDate=[str(start),str(end)],keyword=self.keyword.get().strip())
        result.pop('deptTypeIds',None)
        return result

    def focus_rules(self):
        ids={str(x) for x in self.selected('checkRuleIds')}
        return tuple(o['label'] for o in self.schema['fields']['checkRuleIds']['options'] if str(o['value']) in ids)
