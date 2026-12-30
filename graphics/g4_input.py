"""Foreground-only G4 pad. No hooks, free text, persistent input log or return requests."""
import socket,struct,sys,threading,time,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'boot'))
from monitor_ncm import interfaces,DEVICE,request

def packet(code,x,y):
    if not (0<=code<=5 and 0<=x<640 and 0<=y<800): raise ValueError('outside pad')
    return struct.pack('!2sBBHH',b'G4',code,0,x,y)

def main():
    root=tk.Tk()
    root.title('Apollo G4 · 键鼠验证')
    root.configure(bg='#11172b')
    root.resizable(False,False)
    root.attributes('-topmost',True)
    status=tk.StringVar(value='等待手机连接 · 请保持此窗口在前台')
    tk.Label(root,textvariable=status,bg='#11172b',fg='#54efde',font=('Microsoft YaHei',14,'bold')).pack(pady=12)
    tk.Label(root,text='手机出现双窗口后，在下方区域移动鼠标、点左键，并按几次方向键',bg='#11172b',fg='white').pack(padx=18)
    pad=tk.Canvas(root,width=440,height=330,bg='#352775',highlightthickness=0)
    pad.pack(padx=18,pady=14)
    pad.create_text(220,150,text='移动鼠标  ·  点击  ·  ↑ ↓ ← →',font=('Microsoft YaHei',15,'bold'),fill='white')
    pad.create_text(220,190,text='白点跟随鼠标    黄块跟随方向键    点击切换底条颜色',fill='#cbdaf8')
    dot=pad.create_oval(-20,-20,-10,-10,fill='white')
    sock=socket.socket(socket.AF_INET6,socket.SOCK_DGRAM)
    sock.setblocking(False)
    target=None
    def discover():
        nonlocal target
        while not target:
            for a in interfaces():
                if a.get('Status')!='Up':continue
                try:
                    index=int(a['ifIndex'])
                    s=request(index,'GET','/status')
                    if s.get('root')=='RAM' and s.get('profile')=='temporary-graphics-validation':
                        target=(DEVICE,8081,0,index)
                        return
                except (OSError,ValueError,StopIteration): pass
            time.sleep(.2)
    def refresh():
        if target:
            status.set('已连接 · 现在请移动、点击并按方向键')
            root.after(15500,root.destroy)
        else:root.after(80,refresh)
    counts=[0,0,0]
    last_move=0
    summary=tk.StringVar(value='请点击紫色区域，然后按键盘 ↑ ↓ ← →')
    tk.Label(root,textvariable=summary,bg='#11172b',fg='#ffdf62').pack(pady=8)
    def send(code,x=0,y=0):
        nonlocal last_move
        if code==0 and time.monotonic()-last_move<.03:return
        if code==0:last_move=time.monotonic()
        if not target or root.focus_displayof() is not pad:return
        try:
            sock.sendto(packet(code,x,y),target)
            counts[0 if not code else 2 if code==5 else 1]+=1
            summary.set('已发送    移动 %d    方向键 %d    左键 %d'%tuple(counts))
        except OSError:pass
    def mouse(e,code):
        if code:pad.focus_set()
        if 0<=e.x<440 and 0<=e.y<330:
            pad.coords(dot,e.x-6,e.y-6,e.x+6,e.y+6)
            send(code,e.x*640//440,e.y*800//330)
    pad.bind('<Motion>',lambda e:mouse(e,0))
    pad.bind('<Button-1>',lambda e:mouse(e,5))
    for i,k in enumerate(('Up','Down','Left','Right'),1):
        pad.bind('<KeyPress-'+k+'>',lambda e,code=i:send(code))
    root.after(100,pad.focus_force)
    root.after(120000,root.destroy)
    threading.Thread(target=discover,daemon=True).start()
    refresh()
    root.mainloop()
    sock.close()
    print('Sent motion, arrow, click counts',counts)

if __name__=='__main__':main()
