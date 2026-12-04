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
    frames = [{**start,"pos":[x,y,0.],"ground":ground,"vel":[0.,dy,0.]}
              for x,y,ground,dy in [(.2,196.,True,0.),(.4,196.4,False,.34),
                                     (.6,196.2,False,-.2),(.8,196.,True,0.)]]
    motion = parkour_motion(start,frames)

    def at(tick):
        return actor_poses(header,frames,tick,90,motion=motion)[0]["motion"]

    assert at(0)==[0.,0.,0.,0.,0.]
    assert at(1)[1]>0.
    takeoff = at(1.5)
    assert takeoff[2:]==pytest.approx([.5,.34/.42/2,1.5])
    assert at(2)[0]>at(1)[0]
    assert at(3)[2:4]==pytest.approx([1.,-.2/.42])
    assert at(4)[2:4]==[0.,0.]
    assert at(6)==at(4)
    assert at(1.5)==takeoff
