import base64
from io import BytesIO

from PIL import Image
import pytest

from mcrl.studio import scene, selection
from mcrl.viewer import Viewer, actor_poses, frame_count, parkour_motion


def png(size):
    buffer = BytesIO()
    Image.new("RGB",size,"#ae4482").save(buffer,"PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def test_studio_accepts_only_modern_minecraft_skin_dimensions():
    look = scene(dict(time=12000,shot="follow",slim=True,skin=png((64,64))))
    with Image.open(BytesIO(base64.b64decode(look["skin"]))) as skin:
        assert skin.size==(64,64) and skin.mode=="RGBA"
    assert look["time"]==12000 and look["slim"] is True
    with pytest.raises(ValueError,match="64 × 64"):
        scene(dict(skin=png((128,128))))
    with pytest.raises(ValueError,match="Tageszeit"):
        scene(dict(time=24000))


def test_viewer_rejects_reversed_or_out_of_range_trim(tmp_path):
    viewer = Viewer.__new__(Viewer)
    viewer.length = 12
    with pytest.raises(ValueError,match="Clip bounds"):
        viewer.export(tmp_path/"bad.mp4",9,6)
    with pytest.raises(ValueError,match="Clip bounds"):
        viewer.export(tmp_path/"bad.mp4",0,13)


def test_replay_interpolates_shortest_turn_and_holds_a_finished_ghost():
    header=dict(discipline="parkour",start=dict(pos=[0,196,0],yaw=179,pitch=0,action=0))
    frames=[dict(pos=[1,197,2],yaw=-179,pitch=4,action=64)]
    middle=actor_poses(header,frames,.5,90,color=1,labels=True)[0]
    assert middle["pose"]==[.5,196.5,1,180,2]
    assert middle["label"]=="#90" and middle["color"]==1 and middle["show_label"]
    assert not middle["sneak"]
    finished=actor_poses(header,frames,12,90)[0]
    assert finished["pose"]==[1,197,2,-179,4] and finished["sneak"]


def test_export_rates_preserve_inclusive_clip_length_and_selection_order():
    assert [frame_count(2,9,rate) for rate in (20,30,60)]==[8,12,24]
    assert selection({"episodes":[90,92,91]})==(90,92,91)
    with pytest.raises(ValueError,match="einmal"):
        selection({"episodes":[90,90]})


def test_parkour_animation_is_interpolated_and_stable_when_seeking():
    start = dict(pos=[0.,196.,0.],yaw=0,pitch=0,action=0)
    header = dict(discipline="parkour",start=start)
    frames = [{**start,"pos":[0.,y,z]} for y,z in [(196.4,0.),(196.7,0.),(196.5,.2),(196.,.4)]]
    motion = parkour_motion(start,frames)

    def at(tick):
        return actor_poses(header,frames,tick,90,motion=motion)[0]["motion"]

    assert at(0)==dict(phase=0.,stride=0.,body_yaw=0.,tick=0)
    assert at(1.5)["stride"]==0.
    moving = at(2.5)
    assert moving==pytest.approx(dict(phase=.16,stride=.16,body_yaw=0.,tick=2.5))
    assert at(4)["phase"]>at(3)["phase"]
    assert at(6)==at(4)
    assert at(2.5)==moving


def test_parkour_torso_heading_tracks_movement_separately_from_view():
    start = dict(pos=[0.,196.,0.],yaw=0.,pitch=0,action=0)
    header = dict(discipline="parkour",start=start)
    frames = [{**start,"pos":[x,196.,z],"yaw":yaw}
              for x,z,yaw in [(0.,-.2,0.),(0.,-.2,35.),(0.,-.2,75.),(-.2,-.2,90.)]]
    motion = parkour_motion(start,frames)
    assert [sample[2] for sample in motion]==pytest.approx([0.,0.,0.,25.,44.5])
    actor = actor_poses(header,frames,3.5,90,motion=motion)[0]
    assert actor["motion"]["body_yaw"]==pytest.approx(34.75)
    assert actor["pose"][3]==pytest.approx(82.5)

    crossing = parkour_motion({**start,"yaw":179.},[{**start,"pos":[.01,196.,-.2],"yaw":-179.}])
    assert crossing[-1][2]>179.
