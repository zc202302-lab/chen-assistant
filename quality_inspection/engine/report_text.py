"""Keep reader-facing reasons focused on the service, not rule routing."""
import re


def judgment_reason(text):
    parts=re.split(r'([；;。\n])',text or '')
    visible=[]
    for index in range(0,len(parts),2):
        clause=parts[index]
        if '规则' in clause and re.search(r'适配|匹配|适用|规则\s*\d+',clause):
            continue
        visible.append(clause+(parts[index+1] if index+1<len(parts) else ''))
    return ''.join(visible).strip('；;\n ')
