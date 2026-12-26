import bpy,sys,math
from mathutils import Vector
# Cenários vazios (sem produto) dos Reels e Stories do robô; midia.py coloca o produto em cima do pódio.
# uso: python3 cenario.py 1|2|3|4 saida.png [amostras] [escala]   (precisa: pip install bpy)
var,out=sys.argv[1:3];S=int(sys.argv[3]) if len(sys.argv)>3 else 96;ESC=int(sys.argv[4]) if len(sys.argv)>4 else 100
bpy.ops.wm.read_factory_settings(use_empty=True);sc=bpy.context.scene
def mat(n,c,r=.55,m=0,coat=0):
    k=bpy.data.materials.new(n);k.use_nodes=True;b=k.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value=(*c,1);b.inputs['Roughness'].default_value=r;b.inputs['Metallic'].default_value=m;b.inputs['Coat Weight'].default_value=coat;return k
CREME=mat('creme',(.86,.80,.735),.8);CLARO=mat('claro',(.93,.89,.84),.45);LAR=mat('laranja',(.95,.20,.035),.28,0,.6);VER=mat('vermelho',(.68,.02,.02),.25,0,.6)
def add(o,m,bev=0):
    o.data.materials.append(m)
    if bev:
        b=o.modifiers.new('b','BEVEL');b.width=bev;b.segments=8;b.limit_method='ANGLE'
    for p in o.data.polygons:p.use_smooth=True
    return o
def cil(r,h,x,y,z,m,bev=.03):
    bpy.ops.mesh.primitive_cylinder_add(radius=r,depth=h,location=(x,y,z+h/2),vertices=160);return add(bpy.context.object,m,bev)
def esf(r,x,y,z,m):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r,location=(x,y,z),segments=96,ring_count=48);return add(bpy.context.object,m)
def tor(R,r,x,y,z,rot,m):
    bpy.ops.mesh.primitive_torus_add(major_radius=R,minor_radius=r,location=(x,y,z),rotation=rot,major_segments=160,minor_segments=40);return add(bpy.context.object,m)
# fundo infinito
import bmesh
v=[];n=24;pts=[(-9,0)]+[(5+2.5*math.sin(t*math.pi/2/n),2.5-2.5*math.cos(t*math.pi/2/n)) for t in range(n+1)]+[(7.5,14)]
me=bpy.data.meshes.new('f');me.from_pydata([(x,y,z) for y,z in pts for x in(-14,14)],[],[(2*i,2*i+1,2*i+3,2*i+2) for i in range(len(pts)-1)]);o=bpy.data.objects.new('f',me);sc.collection.objects.link(o);add(o,CREME)
def bloco(x,y,z,lx,ly,lz,m,bev=.03):
    bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,z+lz/2));o=bpy.context.object;o.scale=(lx,ly,lz);bpy.ops.object.transform_apply(scale=True);return add(o,m,bev)
def arco(x,y,w,h,e,m):
    R=w/2;p=[(-R,0)]+[(-R*math.cos(math.pi*i/64),h-R+R*math.sin(math.pi*i/64)) for i in range(65)]+[(R,0)];k=len(p)
    me=bpy.data.meshes.new('a');me.from_pydata([(x+a,y+d,b) for d in(0,e) for a,b in p],[],[list(range(k)),list(range(2*k-1,k-1,-1))]+[(i,(i+1)%k,(i+1)%k+k,i+k) for i in range(k)]);me.update()
    o=bpy.data.objects.new('a',me);sc.collection.objects.link(o);bpy.context.view_layer.objects.active=o
    import bmesh as bm;q=bm.new();q.from_mesh(me);bm.ops.recalc_face_normals(q,faces=q.faces);q.to_mesh(me);q.free();return add(o,m,.03)
if var=='1':
    cil(1.5,.16,0,.1,0,CLARO);tor(1.02,.085,.42,1.2,1.3,(math.radians(90),0,0),LAR);esf(.17,1.72,-.2,.17,VER)
elif var=='2':
    cil(1.5,.16,0,.1,0,CLARO);arco(0,1.1,2.5,2.75,.22,CLARO);esf(.27,-1.62,.35,.27,LAR);esf(.13,1.66,-.35,.13,VER)
elif var=='3':
    cil(1.5,.16,0,.1,0,CLARO);cil(.42,1.25,-1.2,1.35,0,CLARO);cil(.42,.7,1.42,1.2,0,CLARO);esf(.3,1.42,1.2,1.0,LAR);tor(.36,.09,-1.2,1.35,1.70,(math.radians(82),0,math.radians(20)),VER)
elif var=='4':
    cil(1.5,.16,0,.1,0,CLARO)
    d=cil(1.18,.14,-.38,1.35,0,LAR);d.rotation_euler=(math.radians(90),0,0);d.location=(-.38,1.35,1.42)
    esf(.2,-1.68,-.1,.2,CLARO);esf(.13,1.66,-.3,.13,VER)
def luz(p,s,e,al=(0,0,1),c=(1,1,1)):
    d=bpy.data.lights.new('l','AREA');d.energy=e;d.size=s;d.color=c;o=bpy.data.objects.new('l',d);o.location=p;o.rotation_euler=(Vector(al)-Vector(p)).to_track_quat('-Z','Y').to_euler();sc.collection.objects.link(o)
luz((-4,-3.5,6),2.2,330,c=(1,.95,.89));luz((5,-4,3),4,60,c=(1,.97,.95));luz((0,2,7.5),3,90,(0,6,3))
w=bpy.data.worlds.new('w');sc.world=w;w.use_nodes=True;w.node_tree.nodes['Background'].inputs[0].default_value=(1,.96,.92,1);w.node_tree.nodes['Background'].inputs[1].default_value=.6
c=bpy.data.cameras.new('c');co=bpy.data.objects.new('c',c);sc.collection.objects.link(co);sc.camera=co
c.lens=97;c.sensor_fit='HORIZONTAL';c.sensor_width=36
al=Vector((0,0,1.35));co.location=(0,-11.2,2.35);co.rotation_euler=(al-co.location).to_track_quat('-Z','Y').to_euler()
X,Y=1080,1920
c.shift_y=-.145
r=sc.render;r.resolution_x=X;r.resolution_y=Y;r.resolution_percentage=ESC;r.engine='CYCLES';cy=sc.cycles;cy.device='CPU';cy.samples=S;cy.use_denoising=True;cy.transparent_max_bounces=12;cy.max_bounces=6;r.threads_mode='FIXED';r.threads=4
sc.view_settings.view_transform='Standard';r.image_settings.file_format='PNG';r.filepath=out;bpy.ops.render.render(write_still=True)

# onde o produto encosta no pódio, em pixels (usado em midia.py)
from bpy_extras.object_utils import world_to_camera_view as W
bpy.context.view_layer.update()
for p in((0,0,.165),(1,0,.165),(0,0,1.165)):
    q=W(sc,co,Vector(p));print('PX',p,round(q.x*X,1),round((1-q.y)*Y,1))
