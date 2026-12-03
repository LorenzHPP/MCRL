import base64
from io import BytesIO

from PIL import Image
import pytest

from mcrl.studio import scene
from mcrl.viewer import Viewer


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
