"""Build tests/fixtures/sample.capx: a stand-in for a real Construct 2 project.

The .caproj is a copy of a real one (Sway or Beat It, saved by C2 r280); the
layout and event sheets follow the format C2 writes. Replace with real
projects in samples/ for the round-trip tests that matter (test_roundtrip.py
picks up every samples/*.capx).
"""
import io
import struct
import zipfile
import zlib
from pathlib import Path

CRLF = "\r\n"
BOM = "﻿"


def png(w: int, h: int, rgba: tuple[int, int, int, int]) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgba) * w for _ in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def xml(body: str) -> bytes:
    lines = body.strip("\n").split("\n")
    return (BOM + '<?xml version="1.0" encoding="utf-8" ?>' + CRLF + CRLF.join(lines) + CRLF).encode()


CAPROJ = """
<c2project>
    <name>Sway or Beat It</name>
    <description></description>
    <version>1.0.0.0</version>
    <author></author>
    <author-email></author-email>
    <author-website>http://</author-website>
    <app-id>com.mycompany.myapp</app-id>
    <unique-id>2m2oqhlgof90t</unique-id>
    <saved-with-version>28000</saved-with-version>
    <used-plugins>
        <plugin author="Scirra" id="Function" version="1">Function</plugin>
        <plugin author="Scirra" id="Mouse" version="1">Mouse</plugin>
        <plugin author="Scirra" id="Sprite" version="1">Sprite</plugin>
    </used-plugins>
    <used-behaviors />
    <used-effects />
    <configurations>
        <configuration exporter-descname="HTML5" exporter-id="html5" name="HTML5" />
    </configurations>
    <window-size>
        <width>1920</width>
        <height>1080</height>
    </window-size>
    <pixel-rounding>0</pixel-rounding>
    <preview-effects>1</preview-effects>
    <use-loader-layout>0</use-loader-layout>
    <configuration-settings>
        <prop name="Clear background">Yes</prop>
        <prop name="Enable WebGL">On</prop>
        <prop name="Fullscreen in browser">Letterbox scale</prop>
        <prop name="Fullscreen scaling">High quality</prop>
        <prop name="Loader style">Progress bar &amp; logo</prop>
        <prop name="Orientations">Landscape</prop>
        <prop name="Pause on unfocus">No</prop>
        <prop name="Physics engine">Box2D asm.js</prop>
        <prop name="Preview browser">(default)</prop>
        <prop name="Sampling">Linear</prop>
        <prop name="Use high-DPI display">Yes</prop>
    </configuration-settings>
    <object-folder>
        <object-folder name="Menu Page">
            <object-folder name="Buttons">
                <object-type name="StartButton" sid="629562848518928">
                    <plugin id="Sprite" />
                    <animation-folder>
                        <animation framecount="1" loop="0" name="Idle" pingpong="0" repeatcount="1" repeatto="0" sid="462579465291559" speed="5">
                            <frame duration="1" hotspotX="0.5" hotspotY="0.5" />
                        </animation>
                        <animation framecount="1" loop="0" name="Hover" pingpong="0" repeatcount="1" repeatto="0" sid="831458097454711" speed="5">
                            <frame duration="1" hotspotX="0.5" hotspotY="0.5" />
                        </animation>
                        <animation framecount="1" loop="0" name="Clicked" pingpong="0" repeatcount="1" repeatto="0" sid="883657214229461" speed="5">
                            <frame duration="1" hotspotX="0.5" hotspotY="0.5" />
                        </animation>
                    </animation-folder>
                </object-type>
            </object-folder>
        </object-folder>
        <object-folder name="Utilities">
            <object-type name="Function" sid="293520851253892">
                <plugin id="Function" />
            </object-type>
            <object-type name="Mouse" sid="634536332586967">
                <plugin id="Mouse" />
            </object-type>
        </object-folder>
    </object-folder>
    <families>
        <family name="Buttons" plugin-id="Sprite" sid="353720293676369">
            <members>
                <member>StartButton</member>
            </members>
            <instance-variables>
                <instance-variable comment="an action or destination for the button click function" name="action" sid="266292127646907" type="string" />
            </instance-variables>
        </family>
    </families>
    <layout-folder>
        <layout>Menu Page.xml</layout>
    </layout-folder>
    <event-folder>
        <event-folder name="Page Based">
            <event-sheet>Menu Page.xml</event-sheet>
        </event-folder>
        <event-folder name="Function Based">
            <event-sheet>Button Functions.xml</event-sheet>
        </event-folder>
    </event-folder>
    <global-instances>
        <global-instance type="Function" uid="1" />
        <global-instance type="Mouse" uid="2" />
    </global-instances>
    <sounds-folder />
    <music-folder />
    <files-folder>
        <file-folder name="Icons">
            <file name="icon-16.png" />
            <file name="icon-32.png" />
            <file name="icon-114.png" />
            <file name="icon-128.png" />
            <file name="icon-256.png" />
            <file name="loading-logo.png" />
        </file-folder>
    </files-folder>
</c2project>
"""

LAYOUT = """
<c2layout>
    <name>Menu Page</name>
    <sid>119734286437712</sid>
    <event-sheet>Menu Page</event-sheet>
    <size>
        <width>1920</width>
        <height>1080</height>
    </size>
    <margins>
        <horizontal>500</horizontal>
        <vertical>500</vertical>
    </margins>
    <unbounded-scrolling>0</unbounded-scrolling>
    <layers>
        <layer name="Layer 0" sid="742591034568253">
            <initially-visible>1</initially-visible>
            <background-color>255,255,255</background-color>
            <transparent>0</transparent>
            <parallax>
                <x>1</x>
                <y>1</y>
            </parallax>
            <zoom-rate>1</zoom-rate>
            <opacity>1</opacity>
            <force-own-texture>0</force-own-texture>
            <global>0</global>
            <use-render-cells>0</use-render-cells>
            <scale>1</scale>
            <blend-mode>0</blend-mode>
            <effect-fallback>0</effect-fallback>
            <instances>
                <instance type="StartButton" uid="3">
                    <properties>
                        <initial-visibility>Visible</initial-visibility>
                        <initial-animation>Idle</initial-animation>
                        <initial-frame>0</initial-frame>
                        <effect>(none)</effect>
                        <collisions>Enabled</collisions>
                    </properties>
                    <instance-variables>
                        <action>start</action>
                    </instance-variables>
                    <world>
                        <x>960</x>
                        <y>540</y>
                        <z>0</z>
                        <width>256</width>
                        <height>96</height>
                        <depth>0</depth>
                        <hotspotX>0.5</hotspotX>
                        <hotspotY>0.5</hotspotY>
                        <angle>0</angle>
                        <opacity>1</opacity>
                    </world>
                </instance>
            </instances>
            <effects />
        </layer>
    </layers>
    <nonworld-instances />
    <effects />
</c2layout>
"""

SHEET_MENU = """
<c2eventsheet>
    <name>Menu Page</name>
    <events>
        <include>Button Functions</include>
        <event-block sid="511390817216434">
            <conditions>
                <condition id="6" name="On object clicked" sid="297421083650128" type="Mouse">
                    <param id="0" name="Mouse button">0</param>
                    <param id="1" name="Click type">0</param>
                    <param id="2" name="Object clicked">Buttons</param>
                </condition>
            </conditions>
            <actions>
                <action id="0" name="Call function" sid="830617293371555" type="Function">
                    <param id="0" name="Name">&quot;button&quot;</param>
                    <param id="1" name="Parameters">{=Buttons.action}</param>
                </action>
            </actions>
        </event-block>
    </events>
</c2eventsheet>
"""

SHEET_FUNCS = """
<c2eventsheet>
    <name>Button Functions</name>
    <events>
        <comment>Button behaviour shared by every page</comment>
        <event-block sid="194802736659201">
            <conditions>
                <condition id="0" name="On function" sid="602846190277384" type="Function">
                    <param id="0" name="Name">&quot;button&quot;</param>
                </condition>
            </conditions>
            <actions />
            <sub-events>
                <event-block sid="845910364402711">
                    <conditions>
                        <condition id="-14" name="Compare two values" sid="371928465001922" type="System">
                            <param id="0" name="First value">Function.Param(0)</param>
                            <param id="1" name="Comparison">0</param>
                            <param id="2" name="Second value">&quot;start&quot;</param>
                        </condition>
                    </conditions>
                    <actions>
                        <action id="-2" name="Go to layout" sid="480162735590128" type="System">
                            <param id="0" name="Layout">Menu Page</param>
                        </action>
                    </actions>
                </event-block>
            </sub-events>
        </event-block>
        <event-block sid="663018275549260">
            <conditions>
                <condition id="2" name="Cursor is over object" sid="902735618842017" type="Mouse">
                    <param id="0" name="Object">Buttons</param>
                </condition>
            </conditions>
            <actions>
                <action id="4" name="Set animation" sid="235591804476623" type="Buttons">
                    <param id="0" name="Animation">&quot;Hover&quot;</param>
                    <param id="1" name="From">1</param>
                </action>
            </actions>
        </event-block>
    </events>
</c2eventsheet>
"""


def build(out: Path) -> None:
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    files: list[tuple[str, bytes]] = [
        ("Animations\\StartButton\\Clicked\\000.png", png(256, 96, (200, 60, 60, 255))),
        ("Animations\\StartButton\\Hover\\000.png", png(256, 96, (240, 180, 60, 255))),
        ("Animations\\StartButton\\Idle\\000.png", png(256, 96, (60, 120, 220, 255))),
        ("Event sheets\\Button Functions.xml", xml(SHEET_FUNCS)),
        ("Event sheets\\Menu Page.xml", xml(SHEET_MENU)),
        ("Files\\icon-16.png", png(16, 16, (0, 0, 0, 255))),
        ("Layouts\\Menu Page.xml", xml(LAYOUT)),
        ("Sway or Beat It.caproj", xml(CAPROJ)),
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)




# ---- a richer project: more plugins, layers and event constructs ---------------------

RICH_CAPROJ = CAPROJ.replace("<name>Sway or Beat It</name>", "<name>Rich Test</name>").replace(
    """        <object-folder name="Utilities">""",
    """        <object-type name="Ground" sid="100000000000001">
            <plugin id="TiledBg" />
        </object-type>
        <object-type name="Score" sid="100000000000002">
            <plugin id="Text" />
        </object-type>
        <object-type name="Player" sid="100000000000003">
            <plugin id="Sprite" />
            <behaviors>
                <behavior-type name="Platform" sid="100000000000004">
                    <behavior id="Platform" />
                </behavior-type>
            </behaviors>
            <animation-folder>
                <animation framecount="2" loop="1" name="Run" pingpong="0" repeatcount="1" repeatto="0" sid="100000000000005" speed="8">
                    <frame duration="1" hotspotX="0.5" hotspotY="1" />
                    <frame duration="1" hotspotX="0.5" hotspotY="1" />
                </animation>
            </animation-folder>
        </object-type>
        <object-folder name="Utilities">""").replace(
    """        <layout>Menu Page.xml</layout>""",
    """        <layout>Menu Page.xml</layout>
        <layout>Level 1.xml</layout>""").replace(
    """            <event-sheet>Button Functions.xml</event-sheet>
        </event-folder>""",
    """            <event-sheet>Button Functions.xml</event-sheet>
        </event-folder>
        <event-sheet>Level.xml</event-sheet>""")


def _inst(t, uid, x, y, w, h, angle=0, hx=0.5, hy=0.5, props="", extra=""):
    return f"""                <instance type="{t}" uid="{uid}">
                    <properties>
{props}                    </properties>{extra}
                    <world>
                        <x>{x}</x>
                        <y>{y}</y>
                        <z>0</z>
                        <width>{w}</width>
                        <height>{h}</height>
                        <depth>0</depth>
                        <hotspotX>{hx}</hotspotX>
                        <hotspotY>{hy}</hotspotY>
                        <angle>{angle}</angle>
                        <opacity>1</opacity>
                    </world>
                </instance>"""


def _layer(name, sid, insts, visible=1, transparent=0, px=1, bg="255,255,255"):
    body = "\n".join(insts)
    inner = f"""            <instances>
{body}
            </instances>""" if insts else "            <instances />"
    return f"""        <layer name="{name}" sid="{sid}">
            <initially-visible>{visible}</initially-visible>
            <background-color>{bg}</background-color>
            <transparent>{transparent}</transparent>
            <parallax>
                <x>{px}</x>
                <y>{px}</y>
            </parallax>
            <zoom-rate>1</zoom-rate>
            <opacity>1</opacity>
            <force-own-texture>0</force-own-texture>
            <global>0</global>
            <use-render-cells>0</use-render-cells>
            <scale>1</scale>
            <blend-mode>0</blend-mode>
            <effect-fallback>0</effect-fallback>
{inner}
            <effects />
        </layer>"""


SPRITE_PROPS = """                        <initial-visibility>Visible</initial-visibility>
                        <initial-animation>Run</initial-animation>
                        <initial-frame>1</initial-frame>
                        <effect>(none)</effect>
                        <collisions>Enabled</collisions>
"""
TEXT_PROPS = """                        <text>Score: 0</text>
                        <initial-visibility>Visible</initial-visibility>
                        <font>Arial(12)</font>
                        <color>0,0,0</color>
                        <horizontal-alignment>Left</horizontal-alignment>
                        <vertical-alignment>Top</vertical-alignment>
                        <hotspot>Top-left</hotspot>
                        <wrapping>Word</wrapping>
                        <line-height>0</line-height>
"""
TILED_PROPS = """                        <initial-visibility>Visible</initial-visibility>
                        <effect>(none)</effect>
"""
PLATFORM = """
                    <behavior-instances>
                        <behavior-instance type="Platform">
                            <properties>
                                <max-speed>330</max-speed>
                                <acceleration>1500</acceleration>
                                <jump-strength>650</jump-strength>
                                <default-controls>Yes</default-controls>
                            </properties>
                        </behavior-instance>
                    </behavior-instances>"""

RICH_LAYOUT = "\n".join([
    "<c2layout>",
    "    <name>Level 1</name>",
    "    <sid>100000000000010</sid>",
    "    <event-sheet>Level</event-sheet>",
    "    <size>\n        <width>3000</width>\n        <height>1080</height>\n    </size>",
    "    <margins>\n        <horizontal>500</horizontal>\n        <vertical>500</vertical>\n    </margins>",
    "    <unbounded-scrolling>0</unbounded-scrolling>",
    "    <layers>",
    _layer("Background", "100000000000011", [], bg="120,180,255", px=0.5),
    _layer("Main", "100000000000012", [
        _inst("Ground", 10, 0, 900, 3000, 180, hx=0, hy=0, props=TILED_PROPS),
        _inst("Player", 11, 400, 900, 96, 128, hy=1, props=SPRITE_PROPS, extra=PLATFORM),
        _inst("Player", 12, 900, 900, -96, 128, angle=0.5235987756, hy=1, props=SPRITE_PROPS, extra=PLATFORM),
    ], transparent=1),
    _layer("HUD", "100000000000013", [
        _inst("Score", 13, 20, 20, 300, 40, hx=0, hy=0, props=TEXT_PROPS),
    ], transparent=1, px=0),
    _layer("Debug", "100000000000014", [], visible=0, transparent=1),
    "    </layers>",
    "    <nonworld-instances />",
    "    <effects />",
    "</c2layout>",
])

RICH_SHEET = """
<c2eventsheet>
    <name>Level</name>
    <events>
        <variable constant="0" name="Score" sid="100000000000020" static="0" type="number">0</variable>
        <variable constant="1" name="TITLE" sid="100000000000021" static="0" type="text">Level &amp; more</variable>
        <include>Button Functions</include>
        <event-group description="Player movement" inactive="0" sid="100000000000022" title="Movement">
            <sub-events>
                <variable constant="0" name="speed" sid="100000000000023" static="0" type="number">10</variable>
                <event-block any="1" sid="100000000000024">
                    <conditions>
                        <condition id="2" name="Cursor is over object" sid="100000000000025" type="Mouse">
                            <param id="0" name="Object">Player</param>
                        </condition>
                        <condition id="2" inverted="1" name="Cursor is over object" sid="100000000000026" type="Mouse">
                            <param id="0" name="Object">Score</param>
                        </condition>
                    </conditions>
                    <actions>
                        <action behavior="Platform" id="0" name="Set max speed" sid="100000000000027" type="Player">
                            <param id="0" name="Max speed">speed * 33</param>
                        </action>
                    </actions>
                </event-block>
                <event-block disabled="1" sid="100000000000028">
                    <conditions />
                    <actions>
                        <action id="0" name="Set text" sid="100000000000029" type="Score">
                            <param id="0" name="Text">&quot;Score: &quot; &amp; Score</param>
                        </action>
                    </actions>
                </event-block>
            </sub-events>
        </event-group>
        <comment>Unicode: café — 日本語 &lt;ok&gt;</comment>
    </events>
</c2eventsheet>
"""


def build_rich(out: Path) -> None:
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    files = [
        ("Animations\\Player\\Run\\000.png", png(48, 64, (40, 160, 70, 255))),
        ("Animations\\Player\\Run\\001.png", png(48, 64, (30, 120, 50, 255))),
        ("Animations\\StartButton\\Idle\\000.png", png(256, 96, (60, 120, 220, 255))),
        ("Animations\\StartButton\\Hover\\000.png", png(256, 96, (240, 180, 60, 255))),
        ("Animations\\StartButton\\Clicked\\000.png", png(256, 96, (200, 60, 60, 255))),
        ("Event sheets\\Button Functions.xml", xml(SHEET_FUNCS)),
        ("Event sheets\\Level.xml", xml(RICH_SHEET)),
        ("Event sheets\\Menu Page.xml", xml(SHEET_MENU)),
        ("Layouts\\Level 1.xml", xml(RICH_LAYOUT)),
        ("Layouts\\Menu Page.xml", xml(LAYOUT)),
        ("Textures\\Ground.png", png(32, 32, (140, 90, 40, 255))),
        ("Rich Test.caproj", xml(RICH_CAPROJ)),
    ]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    build(Path(__file__).parent / "fixtures" / "sample.capx")
    build_rich(Path(__file__).parent / "fixtures" / "rich.capx")
    print("built tests/fixtures/sample.capx, rich.capx")
