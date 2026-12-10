"""
ROS-2-Node fuer Gestenbefehle: Kamerabild -> MediaPipe -> /pren/dog_command.

Verarbeitet Kamerabilder und liefert Gestenbefehle plus optionales Vorschaubild.

Abonniert:
    /camera/image_raw     sensor_msgs/Image
    /pren/gesture/mute    std_msgs/Bool                pausiert die Gestenerkennung
Veroeffentlicht:
    /pren/dog_command     pren_interfaces/DogCommand   (source = "gesture")
    /pren/gesture/preview sensor_msgs/Image            gespiegeltes Kamerabild (rgb8)

Parameter:
    model_path           Datei hand_landmarker.task
    window_size, min_agreeing, cooldown_s   Glaettung (siehe GestureDebouncer)
    open_palm_window_size, open_palm_min_agreeing   strengere Glaettung fuer SITZ (0 = gleich)
"""

import math
from pathlib import Path
import time

from cv_bridge import CvBridge
from pren_interfaces.msg import DogCommand
from pren_perception.gesture.gesture_command_detector import GestureCommandDetector
from pren_perception.gesture.gesture_debouncer import GestureDebouncer
from pren_perception.gesture.hand_gesture_classifier import NO_GESTURE
from pren_perception.gesture.hand_landmark_detector import HandLandmarkDetector
from pren_perception.gesture.preview import render_gesture_preview
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from std_msgs.msg import Bool


class GestureCommandNode(Node):
    """Erkennt Handgesten im Kamerabild und veroeffentlicht die Befehle."""

    def __init__(self):
        super().__init__('gesture_command')
        self.declare_parameter('model_path', '')
        self.declare_parameter('window_size', 5)
        self.declare_parameter('min_agreeing', 4)
        self.declare_parameter('cooldown_s', 1.0)
        self.declare_parameter('open_palm_window_size', 0)
        self.declare_parameter('open_palm_min_agreeing', 0)

        self._hands = HandLandmarkDetector(Path(self.get_parameter('model_path').value))
        self._detector = GestureCommandDetector(
            find_hands=self._hands.detect,
            debouncer=GestureDebouncer(
                window_size=self.get_parameter('window_size').value,
                min_agreeing=self.get_parameter('min_agreeing').value,
                cooldown_s=self.get_parameter('cooldown_s').value,
                open_palm_window_size=self.get_parameter('open_palm_window_size').value,
                open_palm_min_agreeing=self.get_parameter('open_palm_min_agreeing').value,
            ),
        )
        self._bridge = CvBridge()
        self._muted = False
        self._last_confirmed_label = ''
        self._last_confirmed_until = -math.inf
        self._command_pub = self.create_publisher(DogCommand, '/pren/dog_command', 10)
        self._preview_pub = self.create_publisher(Image, '/pren/gesture/preview', 1)
        # Tiefe 1: immer nur das neueste Bild auswerten, alte verwerfen.
        self.create_subscription(Image, '/camera/image_raw', self._on_image, 1)
        self.create_subscription(Bool, '/pren/gesture/mute', self._on_mute, 10)
        self.get_logger().info('Gestenerkennung bereit (SITZ, PLATZ, AUF).')

    def _on_mute(self, msg: Bool) -> None:
        self._muted = bool(msg.data)
        self.get_logger().info('Gestenerkennung pausiert.' if self._muted
                               else 'Gestenerkennung aktiv.')

    def _on_image(self, msg: Image) -> None:
        frame = self._bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        now = time.monotonic()
        if self._muted:
            hands, result = (), NO_GESTURE
        else:
            command = self._detector.process(frame, now)
            hands, result = self._detector.last_hands, self._detector.last_result
            if command is not None:
                out = DogCommand(command=int(command), source=DogCommand.SOURCE_GESTURE,
                                 confidence=result.confidence)
                out.header.stamp = self.get_clock().now().to_msg()
                self._command_pub.publish(out)
                self._last_confirmed_label = command.name
                self._last_confirmed_until = now + 1.5
                self.get_logger().info(
                    f'Geste erkannt: {command.name} ({result.description})')

        if self._preview_pub.get_subscription_count() > 0:
            confirmed = self._last_confirmed_label if now < self._last_confirmed_until else ''
            rgb = render_gesture_preview(
                frame, hands, result, confirmed_label=confirmed, muted=self._muted)
            preview_msg = self._bridge.cv2_to_imgmsg(rgb, encoding='rgb8')
            preview_msg.header = msg.header
            self._preview_pub.publish(preview_msg)

    def destroy_node(self):
        """Gibt MediaPipe frei."""
        self._hands.close()
        super().destroy_node()


def main(args=None):
    """Startet den gesture_command-Node."""
    rclpy.init(args=args)
    node = GestureCommandNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
