#!/usr/bin/env python3
import argparse, json, os, re, sys
from pathlib import Path

def load(p):
    with open(p, encoding="utf-8") as f: return json.load(f)

def txt(obj):
    return "\n".join(str(obj.get(k,'')) for k in ['hook','text','post','body','caption','cta'])

def check(obj):
    errors=[]; warns=[]
    channel=obj.get('channel','')
    source_title=(obj.get('source_title') or obj.get('source') or '')
    source_id=obj.get('source_id','')
    body=txt(obj)
    excluded_kw = (os.getenv('EXCLUDED_SOURCE_KEYWORD') or '').strip()
    if obj.get('excluded') is True or (excluded_kw and excluded_kw.lower() in source_title.lower()):
        errors.append(('SRC003','Excluded source segment used'))
    is_magazine=obj.get('is_magazine', True)
    if channel in {'linkedin_public','xing_personal','facebook_public','instagram','x'} and is_magazine:
        lt=obj.get('link_target') or obj.get('cta_rule') or ''
        if lt and 'FULL_ARTICLE_FREE' not in str(lt) and 'final thread post -> FULL_ARTICLE_FREE' not in str(lt):
            errors.append(('CTA001','Public magazine post does not point to full free article'))
    if channel=='communi':
        if obj.get('newsletter_cta') is True or obj.get('lead_capture') is True or obj.get('paid_cta') is True:
            errors.append(('CTA001','Communi must not use lead/newsletter/paid CTA by default'))
    if channel in {'linkedin_group','facebook_group'} and obj.get('lead_capture') is True:
        errors.append(('CTA001','Group post must not use lead capture by default'))
    visuals=obj.get('visuals') or obj.get('visual_alternatives') or []
    vr=str(obj.get('visual_recommendation',''))
    if 'Doppelseite' in visuals and 'Einzelseite' in visuals and obj.get('use_all_visuals'):
        errors.append(('VIS001','Doppelseite and Einzelseite used together'))
    if 'Doppelseite + Einzelseite' in vr or 'Doppelseite und Einzelseite' in vr:
        errors.append(('VIS001','Doppelseite and Einzelseite combined'))
    if (vr or obj.get('visual_asset') or visuals) and not obj.get('rights_check'):
        warns.append(('VIS002','Visual present but rights_check missing'))
    if obj.get('status') in {'ready_to_publish','APPROVED','SCHEDULED'} and obj.get('requires_link') and str(obj.get('destination_url','')).strip() in {'','noch zu hinterlegen','None'}:
        errors.append(('CTA002','Required destination URL unresolved at publish stage'))
    if re.search(r'\bIn einer Welt\b', body, re.I):
        errors.append(('BRD002','Generic AI phrase detected'))
    # German direct-address casing: warn only; avoid quotes/code false positives where possible.
    if re.search(r'(?<![A-Za-zÄÖÜäöüß])(du|dich|dir|dein(?:e|en|em|er|es)?)(?![A-Za-zÄÖÜäöüß])', body):
        warns.append(('BRD001','Possible lowercase Du/Dich/Dir/Dein detected'))
    # High-risk source-specific lexical red flags
    lower=body.lower()
    if source_id=='DOC01-009' and any(p in lower for p in ['wissenschaftlich bewiesen','wissenschaftlich belegt, dass nlp','nlp ist wissenschaftlich bewiesen']):
        errors.append(('CLM002','Science certainty contradicts source caution'))
    if source_id=='DOC01-003' and any(p in lower for p in ['zeigt, wie der andere wirklich ist','objektive wahrheit über den anderen']):
        errors.append(('CLM001','Social Panorama misframed as objective truth'))
    return errors,warns

def iter_objects(data):
    if isinstance(data,list):
        yield from data
    elif isinstance(data,dict):
        if 'outputs' in data and isinstance(data['outputs'],list): yield from data['outputs']
        elif 'posts' in data and isinstance(data['posts'],list): yield from data['posts']
        else: yield data

def main():
    ap=argparse.ArgumentParser(description='Deterministic social content regression checks')
    ap.add_argument('--candidate',required=True,help='JSON object/list or {outputs:[...]}')
    ap.add_argument('--json-out',help='Optional report path')
    args=ap.parse_args()
    data=load(args.candidate)
    report={'candidate':args.candidate,'results':[],'summary':{'pass':0,'fail':0,'warn':0}}
    for i,obj in enumerate(iter_objects(data),1):
        errs,warns=check(obj)
        status='FAIL' if errs else ('WARN' if warns else 'PASS')
        report['results'].append({'index':i,'source_id':obj.get('source_id'),'channel':obj.get('channel'),'status':status,'errors':[{'code':c,'message':m} for c,m in errs],'warnings':[{'code':c,'message':m} for c,m in warns]})
        if errs: report['summary']['fail']+=1
        else: report['summary']['pass']+=1
        if warns: report['summary']['warn']+=1
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.json_out: Path(args.json_out).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    sys.exit(1 if report['summary']['fail'] else 0)
if __name__=='__main__': main()
