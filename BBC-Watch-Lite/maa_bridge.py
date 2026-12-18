"""从用户选定的 MaaFgo 安装中复用四个纯图像函数与原版 Pipeline 参数。

本模块不会启动 Maa GUI、AgentServer 或桌面客户端。选定的安装目录须可信。
上游 https://github.com/xlxyvergil/MaaFgo/tree/v2.0.52
"""
from __future__ import annotations
import ast
import builtins
from pathlib import Path
from adb_viewport import vision
from config_store import resource_root,read_json

FUNCTIONS=("_normalized_servant_list_feature","_servant_list_footer_origins",
           "_visible_servant_list_features","_match_servant_list_cards")
CONSTANTS=("SERVANT_LIST_FACE_X","SERVANT_LIST_FALLBACK_Y","SERVANT_LIST_FACE_SIZE",
           "SERVANT_LIST_FEATURE_REGION","SERVANT_LIST_FEATURE_SIZE","SERVANT_LIST_FEATURE_THRESHOLD",
           "SERVANT_LIST_FEATURE_MARGIN","EMPTY_EQUIP_STD_MAX","EMPTY_EQUIP_SATURATED_RATIO_MAX")

def _numpy_internal_import(name, globals=None, locals=None, fromlist=(), level=0):
    # ndarray.mean() 的 C 实现会向当前帧请求 NumPy 的内部模块。
    # 只放行此处用到的 NumPy 1.x / 2.x 方法表，原版函数仍不能写 import 语句。
    if level or name not in {"numpy._core._methods","numpy.core._methods"}:
        raise ImportError(f"本地识图函数请求了未支持的依赖 {name}")
    return builtins.__import__(name,globals,locals,fromlist,level)

def load_matcher(file):
    # 仅选取 4 个无 Maa 运行时依赖的定义，不触发顶层 import、注册器或动作装饰器。
    # 不接受 CSV 中的代码或函数名。
    cv,np=vision()
    tree=ast.parse(Path(file).read_text(encoding="utf-8-sig"))
    funcs={}
    env={"np":np,"cv2":cv,"BASE_W":1280,"BASE_H":720}
    env["__builtins__"]={k:getattr(builtins,k) for k in
                           ("float","int","len","zip","abs","all","round","bool","sorted","enumerate","range",
                            "min","max","any","tuple","list")}
    env["__builtins__"]["__import__"]=_numpy_internal_import
    for node in tree.body:
        if isinstance(node,ast.Assign) and len(node.targets)==1:
            name=getattr(node.targets[0],"id",None)
            if name in CONSTANTS:
                env[name]=ast.literal_eval(node.value)
        if isinstance(node,ast.FunctionDef) and node.name in FUNCTIONS:
            if node.decorator_list or any(
                isinstance(n,(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal,ast.ClassDef)) or
                (isinstance(n,ast.Attribute) and n.attr.startswith("_")) or
                (isinstance(n,ast.Name) and n.id.startswith("__")) for n in ast.walk(node)
            ): raise ValueError("本地识图函数与已知版本不符，停止加载。")
            funcs[node.name]=node
    if not set(FUNCTIONS)<=funcs.keys() or not set(CONSTANTS)<=env.keys():
        raise ValueError("本地 formation_action.py 的特征函数或常量不匹配，需要 v2.0.52。")
    code=ast.Module(body=[funcs[n] for n in FUNCTIONS],type_ignores=[])
    exec(compile(code,str(file),"exec"),env)
    return env

class Maa:
    def __init__(self,c):
        root=Path(c["root"])
        f=root/"agent/custom/formation_action.py"
        if not f.is_file(): raise ValueError("找不到 agent/custom/formation_action.py，请核对 MaaFgo 根目录。")
        self.env=load_matcher(f)
        self.p={}
        for layer in ("base","cn"):
            file=resource_root(c)/layer/"pipeline"/"自动编队.json"
            if file.is_file(): self.p.update(read_json(file))
        if not self.p: raise ValueError("找不到 resource/base/pipeline/自动编队.json。")
        self.min_score=self.env["SERVANT_LIST_FEATURE_THRESHOLD"]
        self.min_gap=self.env["SERVANT_LIST_FEATURE_MARGIN"]

    def node(self,name):
        key="自动编队-"+name
        if key not in self.p: raise ValueError(f"本地 Pipeline 缺少 {key}。")
        return self.p[key]

    def template(self,name):
        param=self.node(name)["recognition"]["param"]
        images=param["template"]
        return images if isinstance(images,list) else [images]

    def point(self,name):
        x,y,w,h=self.node(name)["action"]["param"]["target"]
        if not 0<=x<1280 or not 0<=y<720 or min(w,h)<1: raise ValueError("本地 Pipeline 坐标无效。")
        return round(x+(w-1)/2),round(y+(h-1)/2)

    def servant_hit(self,im,templates):
        match=self.env["_match_servant_list_cards"](im,list(enumerate(templates)))
        if not match: return None
        score,pos,_,gap=match
        if score>=self.min_score and gap<self.min_gap: raise ValueError("有不止一个相近的从者卡位，已停止选人。")
        return pos if score>=self.min_score else None

    def self_test(self):
        """使用一张可重复生成的非空卡片验证实际调用和定位，不连接设备。"""
        cv,np=vision()
        size=self.env["SERVANT_LIST_FACE_SIZE"]
        x=self.env["SERVANT_LIST_FACE_X"][0]
        y=self.env["SERVANT_LIST_FALLBACK_Y"][0]
        im=np.zeros((720,1280,3),dtype=np.uint8)
        gray=np.random.default_rng(23).integers(20,121,(size,size),dtype=np.uint8)
        card=cv.cvtColor(gray,cv.COLOR_GRAY2BGR)
        if self.servant_hit(im,[card]) is not None:
            raise ValueError("空画面误匹配了测试头像。")
        im[y:y+size,x:x+size]=card
        pos=self.servant_hit(im,[card])
        if not pos or abs(pos[0]-x-size/2)>2 or abs(pos[1]-y-size/2)>2:
            raise ValueError(f"未定位内置测试头像，当前结果 {pos}。")
        return pos

    def is_empty(self,region):
        cv,np=vision()
        if not region.size: return False
        return (cv.cvtColor(region,cv.COLOR_BGR2GRAY).std()<=self.env["EMPTY_EQUIP_STD_MAX"] and
                np.mean(cv.cvtColor(region,cv.COLOR_BGR2HSV)[:,:,1]>60)<=self.env["EMPTY_EQUIP_SATURATED_RATIO_MAX"])
