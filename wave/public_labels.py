"""Local display labels. Never derive a title from a path, prompt, or account."""
import os
import re
import unicodedata

SAFE = re.compile(r'[가-힣](?:[가-힣 ]{0,22}[가-힣])?')


def captions(titles, research=False, parallel=False):
    if isinstance(titles,str):
        titles = titles.split('|')
    if not isinstance(titles,list) or len(titles)>4:
        titles = []
    defaults = (['자료 조사','근거 수집과 비교','첫 번째 조사','두 번째 조사']
                if research else ['개발 세션','코드 변경과 검증','첫 번째 작업','두 번째 작업'])
    for i,raw in enumerate(titles):
        if isinstance(raw,str):
            value = unicodedata.normalize('NFC',raw.strip())
            if SAFE.fullmatch(value):
                defaults[i] = value
    if not parallel:
        defaults[3] = ''
    return defaults


def for_plan(plan):
    supplied = plan.get('titles',os.getenv('CCC_PUBLIC_TITLES'))
    return captions(supplied, plan.get('mode')=='research',len(plan.get('tasks',[]))==2)
