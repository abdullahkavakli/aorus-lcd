"""Write a GIF that plays the same motion at 10 and at 4 frames per second, side by
side, to show why the long-GIF guide keeps to 10 frames per second.

Each half is the size of the side screen (320x170) and is drawn black on white,
in the style of Bad Apple!!. It is an illustration drawn by this script, not a
recording of the screen. Touches no hardware.

  python3 -I fps_compare_gif.py OUT.gif
"""
import argparse
import math

from PIL import Image, ImageDraw, ImageFont

PANEL_WIDTH, PANEL_HEIGHT = 320, 170       # the side screen, in pixels
MARGIN = 12                                # around and between the two panels
LABEL_HEIGHT = 26
BORDER = 2
SUPERSAMPLE = 3                            # draw the scene larger, then shrink it, for smooth edges
GREY_LEVELS = 7                            # smooth edges in a small GIF; 7 leaves Pillow's
                                           # transparent colour inside an 8-entry palette

LOOP_MS = 4000
TICK_MS = 50                               # the GIF's own clock: a divisor of every frame time below
RATES = ((10, "10 frames per second: smooth"),
         (4, "4 frames per second: choppy"))

GROUND_Y = 150
BALL_RADIUS = 16
BALL_LEFT, BALL_RIGHT = 25, 295            # the ball's centre travels between these
BOUNCE_HEIGHT = 90
BOUNCES_PER_LOOP = 4
# A clock hand rather than a symmetric wheel: at 4 frames per second a wheel with four arms
# would turn 45 degrees a frame and seem to flip between two poses instead of turning.
# The clock sits above the highest point of the ball's path, so the two never overlap.
CLOCK_CENTRE = (160, 36)
CLOCK_RADIUS = 26
HAND_LENGTH = 20
HAND_TURNS_PER_SECOND = 0.5

FONT_NAMES = ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "DejaVuSans.ttf")
FONT_SIZE = 15

BLACK, WHITE = 0, 255


def label_font():
    for name in FONT_NAMES:
        try:
            return ImageFont.truetype(name, FONT_SIZE)
        except OSError:
            continue
    return ImageFont.load_default(FONT_SIZE)


def scene(ms):
    """The side screen `ms` milliseconds into the loop: a bouncing ball and a turning clock hand."""
    s = SUPERSAMPLE
    im = Image.new("L", (PANEL_WIDTH * s, PANEL_HEIGHT * s), WHITE)
    draw = ImageDraw.Draw(im)
    phase = ms / LOOP_MS                                              # 0 .. 1 over the loop

    draw.line([(0, GROUND_Y * s), (PANEL_WIDTH * s, GROUND_Y * s)], fill=BLACK, width=2 * s)

    across = 1 - abs(2 * phase - 1)                                   # 0 -> 1 -> 0: there and back
    x = BALL_LEFT + (BALL_RIGHT - BALL_LEFT) * across
    height = BOUNCE_HEIGHT * abs(math.sin(math.pi * BOUNCES_PER_LOOP * phase))
    y = GROUND_Y - BALL_RADIUS - height
    r = BALL_RADIUS
    draw.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], fill=BLACK)

    cx, cy = CLOCK_CENTRE
    rim = CLOCK_RADIUS
    draw.ellipse([(cx - rim) * s, (cy - rim) * s, (cx + rim) * s, (cy + rim) * s], outline=BLACK, width=3 * s)
    angle = 2 * math.pi * HAND_TURNS_PER_SECOND * ms / 1000 - math.pi / 2      # starts pointing up
    tip = (cx + HAND_LENGTH * math.cos(angle), cy + HAND_LENGTH * math.sin(angle))
    draw.line([(cx * s, cy * s), (tip[0] * s, tip[1] * s)], fill=BLACK, width=5 * s)
    draw.ellipse([(cx - 5) * s, (cy - 5) * s, (cx + 5) * s, (cy + 5) * s], fill=BLACK)

    return im.reduce(SUPERSAMPLE)                                     # average each block of pixels


def frame_shown_at(ms, frames_per_second):
    """When the frame on screen at `ms` was taken, on a screen that shows that many frames a second."""
    return ms - ms % (1000 // frames_per_second)


def picture(ms, font):
    """Both panels at one tick of the GIF, each showing its own rate's latest frame."""
    width = 2 * PANEL_WIDTH + 3 * MARGIN
    height = 2 * MARGIN + LABEL_HEIGHT + PANEL_HEIGHT
    im = Image.new("L", (width, height), WHITE)
    draw = ImageDraw.Draw(im)
    for column, (frames_per_second, label) in enumerate(RATES):
        left = MARGIN + column * (PANEL_WIDTH + MARGIN)
        top = MARGIN + LABEL_HEIGHT
        draw.text((left + PANEL_WIDTH / 2, MARGIN + LABEL_HEIGHT / 2), label, font=font, fill=BLACK, anchor="mm")
        im.paste(scene(frame_shown_at(ms, frames_per_second)), (left, top))
        draw.rectangle([left - BORDER, top - BORDER, left + PANEL_WIDTH + BORDER - 1, top + PANEL_HEIGHT + BORDER - 1],
                       outline=BLACK, width=BORDER)
    step = 255 / (GREY_LEVELS - 1)
    return im.point(lambda v: round(round(v / step) * step))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    args = parser.parse_args()

    font = label_font()
    frames = [picture(ms, font) for ms in range(0, LOOP_MS, TICK_MS)]
    # Pillow merges identical neighbouring frames and adds up their durations, so the
    # timing stays exact while the file only holds the frames that change.
    frames[0].save(args.out, save_all=True, append_images=frames[1:], duration=TICK_MS, loop=0)
    print(f"{args.out}: {LOOP_MS / 1000:g} s loop, {' vs '.join(str(rate) for rate, _ in RATES)} frames per second")


if __name__ == "__main__":
    main()
