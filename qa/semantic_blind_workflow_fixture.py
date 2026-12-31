"""Independent held-out Q01/Q34 portable product-runner fixture checks.
All browser/provider/file boundaries synthetic; no real credentials/network.
"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import os,json,threading,time,unittest
from unittest.mock import patch
from functools import partial
from hashlib import sha256
from skydive_assist import semantic_intent as si
from skydive_assist.control_session import ControlSession
from skydive_assist.control_runner import ControlRunner
from skydive_assist.control_planner import ControlProposal
from skydive_assist.subject_comparison import compare_subjects
from tests import test_compound_research as t
CORPUS=json.loads(Path(__file__).with_name("semantic_blind_v1.json").read_text(encoding="utf-8"))
class IndependentNativeRouteQA(unittest.TestCase):
 def setUp(self):
  env=patch.dict(os.environ,{"GEMINI_API_KEY":"offline-fixture"});env.start();self.addCleanup(env.stop)
 def exercise(self, index, utterance, topic, name, criteria, source_defs):
  t.TOPICS[topic]=source_defs
  native=t.NativeResearchFixture(topic); cancel=threading.Event()
  helper=t.CompoundResearchRunnerTests()
  output,backend=helper.synthetic_output()
  self.addCleanup(output.close)
  scope=ControlSession(authorized=True,approved_apps=("chrome",),approved_hosts=t.HOSTS,
    allow_provider_frames=True,direct_file_save=True,output_folder=output.root,workspace_identity=output.identity_key,
    allow_compound_research=True,allow_compound_comparison=True,allow_subject_comparison=True,max_actions=30)
  caps=si.capabilities_for(scope)
  data=dict(status="ready",goal="A criteria-based report",clarification="",steps=[dict(kind="subject_report",argument=topic+"\n"+name,count=2,compare=False,criteria=criteria)])
  def resp(data):return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(data,ensure_ascii=False)}]}}]}
  def semantic_transport(url,payload,key):
   self.assertEqual(json.loads(payload['contents'][0]['parts'][0]['text'])['utterance'],utterance); return resp(data)
  plan=si.propose_semantic_intent(utterance,caps,remote_consent=True,guard_ok=lambda:True,transport=semantic_transport)
  canonical=si.canonical_command(plan,caps)
  proposals=[]
  def planner(transcript,context,*,allowed_kinds,screen_parts,guard_ok,remote_consent,pre_send):
   self.assertTrue(guard_ok());self.assertTrue(pre_send());self.assertEqual(context["subject_criteria"],criteria)
   kind=allowed_kinds[0];proposals.append(kind)
   if kind=="launch":return ControlProposal(kind,"chrome")
   if kind=="search":return ControlProposal(kind,topic)
   if kind=="open_link":return ControlProposal(kind,context["eligible_results"][-1]["id"])
   if kind=="summarize":return ControlProposal(kind,"Fixture summary unrelated to verbatim claims")
   return ControlProposal(kind,"")
  received=[]
  def subject_transport(url,payload,key):
   body=json.loads(payload['contents'][0]['parts'][0]['text'])
   received.append(body);print("subject payload keys",tuple(body))
   sources=body["visible_evidence"]
   subjects=[];cells=[]
   for n,source in enumerate(sources,1):
    text=source["text"]; subname=text.split(":")[0]; sid="subject "+str(n)
    quote={"source_id":source.get("id",source.get("source_id")),"quote":text}
    subjects.append(dict(id=sid,name=subname,identity=[quote]))
    for c in range(1,len(criteria)+1):
     cells.append(dict(subject_id=sid,criterion_id="criterion "+str(c),status="observed",evidence=[quote],inference="Fixture inference; visible value stated."))
   return resp(dict(subjects=subjects,cells=cells,recommendation=dict(subject_id="subject 1",basis=[dict(subject_id="subject 1",criterion_id="criterion "+str(c)) for c in range(1,len(criteria)+1)],inference="Fixture relative preference only."),uncertainty="Synthetic public content, not real-world fact."))
  runner=ControlRunner(scope,direct_output=output,planner=planner,subject_comparator=partial(compare_subjects,transport=subject_transport));self.addCleanup(runner.close)
  command=scope.begin_command(canonical,1,1,voice_current=lambda:True)
  self.assertEqual(command.subject_criteria,tuple(criteria))
  with patch("skydive_assist.public_browser.launch_public_browser",return_value=native):
   result=runner.run(command,cancel,foreground=lambda *_:None,guard_ok=lambda:True,bind_broker=lambda _:self.fail("No native editor in direct save"),emit=lambda *_:None)
  self.assertTrue(result.saved,result)
  args=backend.create_text.call_args.args; print("fixture",index,"saved",args[0],"len",len(args[1].encode()),"proposals",proposals)
  self.assertEqual(args[0],(name,));self.assertEqual(len(received),1)
  for criterion in criteria:self.assertIn(criterion,args[1])
  self.assertIn("Fixture relative preference only",args[1]); self.assertIn("Fixture summary unrelated to verbatim claims",args[1])
  self.assertNotIn("Fixture summary unrelated to verbatim claims",repr(received[0]))
 def test_camera(self):
  self.exercise(1,CORPUS[0][1],"beginner photography classes","camera classes.txt",["fees","hours","equipment","beginner suitability"],(
  ("Camera Basics course","https://example.org/camera","Camera Basics: fees $0; hours 4; equipment phone; beginner suitability introductory."),
  ("Lens Starter course","https://example.com/lens","Lens Starter: fees $10; hours 8; equipment phone and camera; beginner suitability introductory."),
  ("Studio intro course","https://example.org/studio","Studio Intro: fees $20; hours 10; equipment camera; beginner suitability introductory.")))
 def test_kitchen(self):
  self.exercise(34,CORPUS[33][1],"gas stove alternatives","kitchen options.txt",["safety","running cost"],(
  ("Electric plate","https://example.org/electric","Electric Plate: safety tip use heatproof table; running cost illustrative $10."),
  ("Solar oven","https://example.com/solar","Solar Oven: safety tip avoid glare; running cost illustrative $0."),
  ("Induction plate","https://example.org/induction","Induction Plate: safety tip cool surface; running cost illustrative $5.")))
if __name__=="__main__":unittest.main(verbosity=2)
