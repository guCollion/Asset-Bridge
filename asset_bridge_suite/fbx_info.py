"""Read only the structural records needed for a conservative static FBX round trip."""
from pathlib import Path
import struct

MAGIC = b"Kaydara FBX Binary  \x00\x1a\x00"
UNSUPPORTED = {b'Deformer', b'AnimationCurve', b'AnimationCurveNode', b'Constraint',
               b'Character', b'ControlSetPlug', b'Cache', b'AnimationStack', b'SubDeformer'}

def require(ok, why="FBX 结构无效或版本不受支持"):
    if not ok:
        raise ValueError(why)

def read_bytes(stream, n):
    data = stream.read(n)
    require(len(data) == n)
    return data

def children(stream, end, record):
    while stream.tell() + record.size <= end:
        stop, count, length, name_size = record.unpack(read_bytes(stream, record.size))
        if not stop:
            return
        name = read_bytes(stream, name_size)
        props_end = stream.tell() + length
        require(stream.tell() <= props_end <= stop <= end)
        yield name, count, props_end, stop
        stream.seek(stop)

def props(f, count, end):
    require(3 <= count)
    values = []
    for _ in range(3):
        kind = read_bytes(f,1)
        if kind == b'S':
            n = int.from_bytes(read_bytes(f,4),'little')
            require(n < 65536 and f.tell()+n <= end)
            values.append(read_bytes(f,n).split(b'\x00\x01')[0].decode('utf8'))
        elif kind in (b'L',b'I'):
            values.append(int.from_bytes(read_bytes(f,8 if kind==b'L' else 4),'little',signed=True))
        else:
            raise ValueError("无法识别 FBX 记录")
    require(f.tell() <= end)
    return values

class Structure:
    def __init__(self,path):
        path = Path(path)
        objects = {}
        links = []
        with path.open("rb") as stream:
            require(read_bytes(stream,len(MAGIC))==MAGIC,"仅支持二进制 FBX")
            version = int.from_bytes(read_bytes(stream,4),'little')
            require(7000<=version<8000,"请选择二进制 FBX 7.x")
            fmt = struct.Struct('<QQQB' if version>=7500 else '<IIIB')
            for section,_,start,stop in children(stream,path.stat().st_size,fmt):
                if section not in (b'Objects',b'Connections'):
                    continue
                stream.seek(start)
                for key,count,end,_ in children(stream,stop,fmt):
                    if section==b'Connections':
                        if key==b'C':
                            mode,child,parent=props(stream,count,end)
                            if mode=='OO':
                                links.append((child,parent))
                        continue
                    require(key not in UNSUPPORTED,"FBX 含动画、骨骼、变形器或约束，只支持静态网格")
                    if key not in (b'Model', b'Geometry', b'Material', b'NodeAttribute'):
                        continue
                    ident,name,kind=props(stream,count,end)
                    require(isinstance(ident,int) and isinstance(name,str) and isinstance(kind,str))
                    if key==b'NodeAttribute':
                        require(kind in ('Null',''),"FBX 含非静态节点 "+kind)
                        continue
                    if key==b'Model':
                        require(kind in ('Null','Mesh'),"FBX 含非静态物体 "+kind)
                    if key==b'Geometry':
                        require(kind=='Mesh',"请先转成静态网格")
                    require(ident not in objects)
                    objects[ident]=(key,name,kind)
        nodes={i:name for i,(key,name,kind) in objects.items() if key==b'Model' and i}
        require(nodes and all(nodes.values()),"没有可绑定的具名模型")
        require(len(set(n.casefold() for n in nodes.values()))==len(nodes),"FBX 内物体重名，无法安全回写")
        self.models=tuple(nodes.values())
        self.parents={name:'' for name in self.models}
        self.materials=tuple(dict.fromkeys(name for key,name,k in objects.values() if key==b'Material' and name))
        self.meshes=set()
        self.slots={name:[] for name in self.models}
        for child,parent in links:
            if child in nodes and parent in nodes:
                require(not self.parents[nodes[child]],"FBX 层级不唯一")
                self.parents[nodes[child]]=nodes[parent]
            if parent in nodes and child in objects:
                key,name,kind=objects[child]
                if key==b'Geometry':
                    self.meshes.add(nodes[parent])
                if key==b'Material':
                    self.slots[nodes[parent]].append(name)
        require(self.meshes,"未找到可编辑的静态网格")
        require(self.meshes=={nodes[i] for i in nodes if objects[i][2]=='Mesh'},"网格与物体对应关系异常")

    def compare(self,other):
        require(self.parents==other.parents and self.meshes==other.meshes,
                "导出的网格名称或层级已改变，已保护原 FBX。请恢复原结构。")
        for name in self.meshes:
            if self.slots[name]:
                require(self.slots[name]==other.slots[name],
                        "材质槽名称或顺序已改变，已保护原 FBX。请保留材质槽并修改材质属性。")
