"""scripts/interactive_install_smoke.py: the pseudo-terminal driver the bootstrap-smoke job uses (POSIX only)."""
import os,sys,unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))


@unittest.skipIf(os.name=='nt','needs a POSIX pseudo-terminal')
class Driver(unittest.TestCase):
    def setUp(self):
        import interactive_install_smoke
        self.run_=interactive_install_smoke.run

    def test_answers_a_prompt_on_the_terminal(self):
        code,seen=self.run_([sys.executable,'-c',"import sys;print('Name? ',end='',file=sys.stderr,flush=True);print('got',input(),file=sys.stderr)"],
                            [('Name\\?','ada'),('never shown','x')],timeout=60)
        self.assertEqual(code,0);self.assertIn('got ada',seen)

    def test_under_a_pipe_the_answer_comes_from_dev_tty(self):   # how install.sh reads answers under `curl | sh`
        script='[ -t 0 ] && echo stdin-is-a-terminal >&2; printf "Name? " >&2; read x </dev/tty; echo "got $x" >&2'
        code,seen=self.run_(['sh','-c',script],[('Name\\?','bob')],stdin='pipe',timeout=60)
        self.assertEqual(code,0);self.assertIn('got bob',seen);self.assertNotIn('stdin-is-a-terminal',seen)

    def test_an_unanswered_prompt_times_out(self):
        code,_=self.run_([sys.executable,'-c','input()'],[],timeout=2)
        self.assertIsNone(code)


if __name__=='__main__':
    unittest.main()
