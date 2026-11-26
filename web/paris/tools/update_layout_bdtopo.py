import json, math
from shapely.geometry import Polygon, Point
city=json.load(open('data/osm/city.bdtopo.json'))
layout=json.load(open('data/layout.json'))
plaza=[a for a in city['areas'] if a.get('kind')=='plaza' and 'République' in (a.get('name') or '')][0]
plaza_poly=plaza['poly']
city['meta']['extent']={'w':1300,'h':1330}
city['meta']['plazaName']='Place de la République (BD TOPO)'
city['meta']['note']='Real IGN BD TOPO footprints/heights/roads/areas; cameras and coverage authored in layout.json.'
json.dump(city,open('data/city.json','w'),ensure_ascii=False,separators=(',',':'))
print('city.json',len(city['buildings']),'buildings',len(city['roads']),'roads',len(city['areas']),'areas')

layout['meta']['extent']={'w':1300,'h':1330}
layout['meta']['squareSource']='IGN BD TOPO place=Place de la République'
layout['meta']['monument']={'x':38.6,'z':-1.4}
layout['meta']['plazaPoly']=plaza_poly

bs=[Polygon(b['poly']) for b in city['buildings']]
spots={
 'cam-01':((-48,-105),(30,-20),9.5),
 'cam-02':((160,-100),(60,0),9.5),
 'cam-03':((178,-20),(40,0),11.0),
 'cam-04':((178,100),(70,15),9.5),
 'cam-05':((55,112),(50,0),10.0),
 'cam-06':((-78,108),(40,5),9.0),
 'cam-07':((-88,0),(40,0),10.0),
}
for cam in layout['cameras']:
    cid=cam['id']
    if cid=='cam-08':
        cam['pos']=[105,4.6,-13]; cam['yaw']=260; cam['pitch']=-10; cam['range']=70
        cam['zone']='广场东 · 地铁 République 口'
        continue
    (x,z),(tx,tz),hy=spots[cid]
    best=None
    for b in bs:
        d=b.exterior.distance(Point(x,z))
        if best is None or d<best[0]: best=(d,b)
    d,b=best
    p=b.exterior.interpolate(b.exterior.project(Point(x,z)))
    c=b.centroid
    ox,oz=p.x-c.x,p.y-c.y; L=math.hypot(ox,oz) or 1
    nx,nz=p.x+ox/L*1.2,p.y+oz/L*1.2
    yaw=math.degrees(math.atan2(tx-nx,-(tz-nz)))%360
    pitch=-math.degrees(math.atan2(hy,max(6,math.hypot(tx-nx,tz-nz))))
    cam['pos']=[round(nx,1),hy,round(nz,1)]
    cam['yaw']=round(yaw,1); cam['pitch']=round(pitch,1); cam['range']=130
    print(cid,'->',cam['pos'],'yaw',cam['yaw'],'pitch',cam['pitch'],'dist',round(d,1))

layout['blindSpots']=[
 {"id":"B-01","name":"纪念碑基座背侧","poly":[[45,-12],[58,-12],[58,10],[45,10]],"reason":"纪念碑基座与水池遮挡，视锥阴影区","area":156},
 {"id":"B-02","name":"莫里斯柱背侧","poly":[[124,50],[134,50],[134,62],[124,62]],"reason":"广告柱与咖啡座雨棚形成遮挡","area":120},
 {"id":"B-03","name":"东北脚手架","poly":[[145,-90],[165,-88],[163,-72],[143,-74]],"reason":"立面修缮脚手架遮挡","area":340},
 {"id":"B-04","name":"地铁北口楼梯井","poly":[[-65,-95],[-45,-95],[-45,-80],[-65,-80]],"reason":"地下楼梯井，地面枪机无法覆盖","area":300},
 {"id":"B-05","name":"东侧支路转角","poly":[[170,40],[185,42],[183,58],[168,56]],"reason":"建筑转角与行道树遮挡","area":250},
 {"id":"B-06","name":"西南树阵后","poly":[[-40,70],[-10,70],[-10,90],[-40,90]],"reason":"行道树冠层遮挡低点位视线","area":600},
]
layout['paths']=[
 {"id":"P1","name":"地铁北口 ↔ 广场","points":[[-54.9,-87.3],[-40,-60],[-20,-30],[10,-5]],"weight":0.23,"kind":"metro"},
 {"id":"P2","name":"圣马丁大道 东西向","points":[[-260,-95],[-80,-92],[0,-90],[120,-88]],"weight":0.12,"kind":"boulevard"},
 {"id":"P3","name":"共和国大道 东向","points":[[130,30],[180,45],[260,70]],"weight":0.62,"kind":"avenue"},
 {"id":"P4","name":"北向 圣马丁门","points":[[-55,-90],[-60,-180],[-65,-300]],"weight":0.08,"kind":"street"},
 {"id":"P5","name":"南向 巴士底","points":[[40,95],[45,180],[50,300]],"weight":0.15,"kind":"street"},
 {"id":"P6","name":"西向 马让塔","points":[[-90,0],[-180,-5],[-300,-10]],"weight":0.05,"kind":"boulevard"},
]
layout['zones']=[
 {"id":"Z1","name":"东侧集结区","kind":"gather","poly":[[60,-10],[120,-10],[130,35],[65,40]]},
 {"id":"Z2","name":"冲突核心区","kind":"clash","poly":[[78,-30],[128,-30],[128,0],[78,0]]},
 {"id":"Z3","name":"东侧疏散通道","kind":"exit","poly":[[138,-20],[190,-20],[190,40],[138,40]]},
 {"id":"Z4","name":"北侧地铁口","kind":"metro","poly":[[-80,-100],[-20,-100],[-20,-65],[-80,-65]]},
 {"id":"Z5","name":"南侧公交/咖啡","kind":"public","poly":[[0,45],[70,45],[70,100],[0,100]]},
 {"id":"Z6","name":"纪念碑广场","kind":"monument","poly":[[10,-35],[70,-35],[70,35],[10,35]]},
]
layout['pois']=[
 {"id":"poi-monument","kind":"monument","name":"Monument à la République","x":38.6,"z":-1.4,"yaw":0},
 {"id":"poi-metro-b","kind":"metro","name":"République · 北口","x":-54.9,"z":-87.3,"yaw":90},
 {"id":"poi-metro-c","kind":"metro","name":"République · 东口","x":104.8,"z":-13.3,"yaw":270},
 {"id":"poi-metro-d","kind":"metro","name":"République · 南口","x":13.4,"z":48.0,"yaw":0},
 {"id":"poi-kiosk","kind":"kiosk","name":"莫里斯广告柱","x":120,"z":55,"yaw":0},
 {"id":"poi-cafe","kind":"cafe","name":"Le République 咖啡露台","x":125,"z":-20,"yaw":180},
 {"id":"poi-scaffold","kind":"scaffold","name":"东北立面修缮","x":155,"z":-80,"yaw":0},
 {"id":"poi-bus","kind":"bus","name":"伏尔泰大道公交站","x":40,"z":95,"yaw":0},
 {"id":"poi-police","kind":"police","name":"第 11 区警署（调度点）","x":-250,"z":-120,"yaw":0},
]
layout['storyZones']={"gatherCenter":[95,10],"clashCenter":[105,-15],
 "exitTargets":[{"pathId":"P3","label":"东 · 共和国大道","ratio":0.62},{"pathId":"P1","label":"北 · 地铁北口","ratio":0.23},{"pathId":"P5","label":"南 · 巴士底方向","ratio":0.15}]}
layout['police']={"station":[-250,-120],"units":[
 {"id":"U-07","name":"第 11 区巡逻一组","x":-180,"z":-30,"eta":180},
 {"id":"U-12","name":"BAC 夜间机动组","x":250,"z":80,"eta":240},
 {"id":"MED-1","name":"SAMU 急救一组","x":-80,"z":130,"eta":300}]}
json.dump(layout,open('data/layout.json','w'),ensure_ascii=False,indent=2)
print('layout updated')
