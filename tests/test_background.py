"""core/background.py spawn_detached on Windows: a console program started by a background worker must not get a visible window."""
import os,sys,tempfile,time,unittest
from pathlib import Path
from core.background import spawn_detached

# The worker starts a child the way core/triggers.py starts git: no creationflags. The child records whether its console
# window is visible and whether it shares the worker's console. The second check matters where Windows Terminal hosts new
# consoles: GetConsoleWindow then returns a hidden placeholder even for a console that opened a terminal window.
CHILD=("import ctypes,sys;from ctypes import wintypes as w;k=ctypes.windll.kernel32;u=ctypes.windll.user32;"
       "k.GetConsoleWindow.restype=w.HWND;u.IsWindowVisible.argtypes=[w.HWND];h=k.GetConsoleWindow();"
       "pids=(w.DWORD*16)();n=k.GetConsoleProcessList(pids,16);"
       "open(sys.argv[1],'w').write(('visible' if h and u.IsWindowVisible(h) else 'hidden')+' '+('shared' if int(sys.argv[2]) in list(pids)[:n] else 'own'))")
WORKER="import os,subprocess,sys;subprocess.run([sys.executable,'-c',sys.argv[1],sys.argv[2],str(os.getpid())])"

@unittest.skipUnless(os.name=='nt','Windows console windows')
class HiddenConsole(unittest.TestCase):
    def test_a_program_run_by_a_background_worker_opens_no_visible_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'console.txt'
            spawn_detached([sys.executable,'-c',WORKER,CHILD,str(out)])
            deadline=time.monotonic()+20
            while not (out.exists() and out.read_text()) and time.monotonic()<deadline:time.sleep(0.05)
            self.assertEqual(out.read_text(),'hidden shared')

if __name__=='__main__':unittest.main()
