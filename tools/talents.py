"""Builds app/foreverline_app/talents.json: trees from WoWSims, German texts and icons from the game's tables.

WoWSims has the English text of every rank with the numbers filled in. The game's raw texts hold placeholders ($s1).
The numbers are read off the English text and put into the German one."""

#   python3 tools/talents.py <checkout of github.com/wowsims/forever> <game build, e.g. 1.60.1.71619>
# Needed again when a patch changes talents. Numbers that depend on spell power are shown without it.
import csv, json, os, re, sys, time, urllib.request

csv.field_size_limit(10**9)
W, BUILD = sys.argv[1].rstrip('/') + '/', sys.argv[2]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app', 'foreverline_app', 'talents.json')
os.makedirs('/tmp/talents', exist_ok=True)
os.chdir('/tmp/talents')
for name in ('Spell.enUS', 'Spell.deDE', 'SpellName.deDE', 'SpellMisc', 'TraitDefinition'):
    if not os.path.exists(name + '.csv'):
        table, _, loc = name.partition('.')
        q = urllib.request.Request(f'https://wago.tools/db2/{table}/csv?build={BUILD}' + (f'&locale={loc}' if loc else ''),
                                   headers={'User-Agent': 'foreverline.de talent data'})
        open(name + '.csv', 'wb').write(urllib.request.urlopen(q, timeout=300).read())
        time.sleep(2)
def tab(f,key='ID'): return {int(r[key]):r for r in csv.DictReader(open(f,encoding='utf-8'))}
en,de=tab('Spell.enUS.csv'),tab('Spell.deDE.csv'); nd=tab('SpellName.deDE.csv')
misc={}
for r in csv.DictReader(open('SpellMisc.csv')): misc.setdefault(int(r['SpellID']),int(r['SpellIconFileDataID']))
trait=tab('TraitDefinition.csv'); tips=json.load(open(W+'assets/database/tooltips.json'))['spells']
HOLE=re.compile(r'\$\{[^}]*\}(?:\.\d)?|\$[/*]?-?\d*;?[0-9]*[a-zA-Z]+\d*|\$<\w+>')
FIX={'$lEinsatz:Einsätze Eurer':'$lEinsatz:Einsätze; Eurer'}     # a slip in the German game text
def clean(s):
    for a,b in FIX.items(): s=s.replace(a,b)
    s=re.sub(r'\$\?[^\[]*\[([^\]]*)\]\[[^\]]*\]',r'\1',s)              # $?condition[yes][no]
    s=re.sub(r'\$@spelltooltip(\d+)',lambda m:TAB[int(m.group(1))]['Description_lang'],s)
    return re.sub(r'\s+',' ',re.sub(r'\|[cC][0-9a-fA-F]{8}|\|[rR]','',s)).strip()
TAB=en
def number(o):
    """A computed value at level 60 without spell power, attack power and other talents"""
    if isinstance(o,(int,float)): return o
    if 'fx' in o: return number(o['fx'])
    if 'b' in o: return o['b']
    if 'v' in o and isinstance(o['v'],str): return 60 if o['v']=='PL' else 0
    if 'o' in o:
        if o['o']=='cond': return number(o['a'][1 if number(o['a'][0]) else 2])
        a=[number(x) for x in o['a']]
        if o['o']=='*':
            r=1
            for x in a: r*=x
            return r
        if o['o']=='+': return sum(a)
        if o['o'] in ('max','min'): return max(a) if o['o']=='max' else min(a)
        if o['o'] in ('>','>=','<','<=','='): return {'>':a[0]>a[1],'>=':a[0]>=a[1],'<':a[0]<a[1],'<=':a[0]<=a[1],'=':a[0]==a[1]}[o['o']]
        if o['o']=='-': return a[0]-sum(a[1:])
        if o['o']=='/': return a[0]/a[1]
        if o['o'] in ('floor','round'): return int(a[0])
    if 't' in o: return 0          # the rank of another talent
    raise ValueError(o)
def part(p):
    if isinstance(p,str): return p
    if 'if' in p: return ''.join(map(part,p['y']))
    x=number(p['n']); x=abs(x) if p.get('abs') else x
    return f"{x:.{p.get('p',0)}f}" if x!=int(x) else str(int(x))
def tokens(s):
    """[text, hole, text, …]; also $lone:many; and $@spellname"""
    out=[];p=0
    for m in re.finditer(r'\$[lL]([^:;]*):([^;]*);|\$@spell(?:name|desc|icon)\d+|'+HOLE.pattern,s):
        out+= [('t',s[p:m.start()]),('h',m.group(0))]; p=m.end()
    return out+[('t',s[p:])]
def plural(h,n):
    m=re.match(r'\$[lL]([^:;]*):([^;]*);',h); return m and (m.group(1) if n in('1','1.0') else m.group(2))
def fill(raw_en,done,raw_de):
    global TAB
    TAB=en; raw_en,done=clean(raw_en),clean(done)
    TAB=de; raw_de=clean(raw_de); TAB=en
    T=tokens(raw_en); rx='';names=[]
    for k,v in T:
        if k=='t': rx+=re.sub(r'(\\ )+',r'\\s*',re.escape(v))
        elif re.match(r'\$[lL][^;]*:',v): rx+='(?:'+'|'.join(map(re.escape,re.match(r'\$[lL]([^:;]*):([^;]*);',v).groups()))+')'
        elif v.startswith('$@'): return None
        else: names.append(v); rx+=r'(.+?)'
    m=re.fullmatch(rx,done)
    if not m: return None
    val={}
    for n,v in zip(names,m.groups()):
        if val.setdefault(n,v)!=v: return None
    out='';last=''
    for k,v in tokens(raw_de):
        if k=='t': out+=v; f=re.findall(r'\d+(?:[.,]\d+)?',v); last=f[-1] if f else last
        elif re.match(r'\$[lL][^;]*:',v): out+=plural(v,last)
        elif v in val:
            x=val[v]
            x=re.sub(r'(\d)\.(\d)',r'\1,\2',x); x=re.sub(r'(\d) to (\d)',r'\1 bis \2',x); x=re.sub(r'\bsec\b\.?','Sek.',x); x=re.sub(r'\bmin\b\.?','Min.',x); x=re.sub(r'\bhours?\b|\bhrs?\b\.?','Std.',x)
            out+=x; f=re.findall(r'\d+(?:[.,]\d+)?',x); last=f[-1] if f else last
        else: return None
    return out.replace('Sek..','Sek.').replace('Min..','Min.')
def text(x): return clean(''.join(map(part,x))) if isinstance(x,list) else clean(x)
out, bad = {}, []
for c in ('warrior', 'priest', 'druid', 'paladin', 'hunter', 'rogue', 'mage', 'warlock', 'shaman'):
    out[c.upper()] = []
    for t in json.load(open(W + f'ui/sim/talents/trees/{c}.json')):
        L = []
        for x in t['talents']:
            s, tip, at = x['spellId'], tips[str(x['spellId'])], x['location']
            ranks = [text(r) for r in tip.get('x') or [tip['d']]]
            if len(ranks) != x['maxPoints']:
                print('ranks', x['fancyName'], len(ranks), x['maxPoints'])
            german = [fill(en[s]['Description_lang'], r, de[s]['Description_lang']) for r in ranks]
            if not all(german):
                bad.append((c, x['fancyName'], s, ranks[0], de[s]['Description_lang']))
            need = x.get('prereqLocation')
            L.append({'n': [x['fancyName'], nd[s]['Name_lang']], 'at': [at['rowIdx'], at['colIdx']], 'max': x['maxPoints'],
                      'icon': int(trait.get(x['definitionId'], {}).get('OverrideIcon') or 0) or misc[s],
                      'need': [need['rowIdx'], need['colIdx']] if need else None,
                      'en': ranks, 'de': german if all(german) else ranks})
        out[c.upper()].append({'name': t['name'], 't': L})
json.dump(out, open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
print(sum(len(t['t']) for v in out.values() for t in v), 'talents, without German text:', bad)
