import json, urllib.parse, urllib.request, time, sys
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
terms=["巴黎 游行","巴黎 示威","巴黎 骚乱","巴黎 冲突","法国 游行 巴黎","巴黎 共和国广场","巴黎 黄马甲","巴黎 街头 实拍","法国 抗议 现场","巴黎 警察 冲突","巴黎 暴乱","法国 骚乱 2026","巴黎 10月17日","巴黎 人群 街头"]
out={}
for term in terms:
    url="https://api.bilibili.com/x/web-interface/search/type?"+urllib.parse.urlencode({"search_type":"video","keyword":term,"page":1})
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Referer":"https://www.bilibili.com/"})
    try:
        d=json.loads(urllib.request.urlopen(req,timeout=15).read())
    except Exception as e:
        print("ERR",term,e); continue
    res=(d.get("data") or {}).get("result") or []
    print("###",term,len(res))
    for v in res[:20]:
        dur=v.get("duration","")
        title=v.get("title","").replace("<em class=\"keyword\">","").replace("</em>","")
        bvid=v.get("bvid"); play=v.get("play"); author=v.get("author"); pub=v.get("pubdate")
        print(f"{bvid}\t{dur}\t{play}\t{author}\t{title}")
        out.setdefault(term,[]).append({"bvid":bvid,"title":title,"duration":dur,"play":play,"author":author,"pubdate":pub,"pic":v.get("pic"),"desc":v.get("description","")[:300]})
    time.sleep(1.0)
json.dump(out,open("data/real/bili_search.json","w"),ensure_ascii=False,indent=1)
print("saved",sum(len(v) for v in out.values()))
