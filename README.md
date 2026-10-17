# Stroke Risk Detection System

> **NOTE**
> This is an **academic student project** intended for research, learning, and technology demonstration purposes. The system is **not a commercial medical device** and does not replace professional medical diagnosis or prescription.

---

## System Architecture

Below is the data flow and structure of the processing modules within the system:

```mermaid
flowchart TD
    Camera["Camera Source\n(Webcam / RTSP Stream)"] --> CameraManager["CameraManager\n(Connection & Auto-reconnect)"]
    CameraManager --> PoseEstimator["PoseEstimator\n(MediaPipe 33 Landmarks)"]
    
    PoseEstimator --> FallDetector["FallDetector\n(Vertical Velocity & State Machine)"]
    PoseEstimator --> ImmobilityDetector["ImmobilityDetector\n(Movement Tracking & Timer)"]
    
    CameraManager -. Raw Frame .-> EnvironmentAnalyzer["EnvironmentAnalyzer\n(Furniture & Safe Zones Detection)"]
    
    FallDetector --> StrokeRiskEngine["StrokeRiskEngine\n(Post-Fall Escalation & Stroke Warning)"]
    ImmobilityDetector --> StrokeRiskEngine
    EnvironmentAnalyzer --> StrokeRiskEngine
    
    StrokeRiskEngine --> AlertManager["AlertManager\n(Alert Coordination & Cooldown)"]
    StrokeRiskEngine --> Dashboard["Web Dashboard\n(Flask MJPEG Stream & Status API)"]
    
    AlertManager --> Ntfy["Ntfy Mobile Push\n(Instant Phone Alerts)"]
    AlertManager --> Email["Email SMTP\n(Medical Reports)"]
    AlertManager --> Sound["Audio Alert\n(Siren)"]
```

### Module Descriptions

1. **CameraManager**: Captures the video stream from a local Webcam or an IP Camera's RTSP stream. Handles resolution configuration, FPS, and an automatic reconnection mechanism upon network loss.
2. **PoseEstimator**: Utilizes the Google MediaPipe Pose algorithm to extract 33 normalized body landmarks in real-time. Calculates the body's center of mass (`torso_center`), estimated height (`body_height`), and body angle (`body_angle`).
3. **FallDetector**: Detects sudden falls based on the vertical drop velocity of the torso and head, combined with a multi-stage Finite State Machine (FSM).
4. **ImmobilityDetector**: Measures the total body displacement against an anchor posture when the subject is on the floor to detect prolonged immobility.
5. **EnvironmentAnalyzer**: Recognizes the living environment context (beds, sofas, custom safe zones) to filter out natural resting behaviors and reduce false positives.
6. **StrokeRiskEngine**: The central coordinator. Aggregates fall and immobility events, applies post-fall escalation (automatic stroke warning escalation when immobility follows a fall), determines the overall stroke risk level, and renders the HUD on the video frame.
7. **AlertManager**: Manages non-blocking asynchronous alerts via Ntfy, Email, and local audio. Integrates a cooldown mechanism to prevent notification spam.
8. **Dashboard**: A Flask-based web application providing real-time monitoring via MJPEG streaming, system settings, and RESTful APIs for status updates.

---

## Detection Algorithms

### 1. Fall Detection

- **Working Principle**:
  - The system maintains a sliding queue of movement history normalized by skeletal body length $L$.
  - Vertical fall velocity is calculated based on the rate of change of the torso's and nose's Y-coordinates.
  - Combines velocity with the `body_angle` relative to the horizontal plane. A rapid transition from upright to lying/crumpled triggers the fall logic.
  - Uses a **Finite State Machine (FSM)** with states: `STANDING`, `FALLING`, `ON_FLOOR`, and `CONFIRMED_FALL`.
  - If the subject recovers before the `FALL_RECOVERY_TIMEOUT` (3 seconds), the alert is canceled.

### 2. Immobility Detection & Post-Fall Stroke Warning

- **Working Principle**:
  - After a fall or sudden collapse, a stroke victim often remains immobile on the floor.
  - The system continuously calculates the average displacement of keypoints relative to an anchor posture when lying on the floor.
  - If the displacement remains below `IMMOBILITY_MOVEMENT_THRESHOLD`, a timer tracks the duration and escalates alerts (`low` -> `medium` -> `high` -> `critical`).
  - **Post-Fall Escalation**: If immobility occurs within `POST_FALL_ESCALATION_WINDOW` (5 minutes) after a detected fall, the system immediately escalates the severity and confidence to issue an urgent stroke alert.

---

## Customization & Configuration

All system operational parameters are centralized in `config.py`. You can easily adjust sensitivities to fit realistic room environments.

| Parameter | Default Value | Description |
|:---|:---:|:---|
| `FALL_VELOCITY_THRESHOLD` | `1.2` | Minimum vertical drop velocity ($L$/s) to detect a fall. |
| `LYING_ANGLE` | `45.0` | Body angle threshold (degrees) for lying posture. |
| `FALL_RECOVERY_TIMEOUT` | `3.0` | Grace period (seconds) before confirming a fall alert. |
| `IMMOBILITY_SEVERITY_STEPS` | `3s..15s` | Escalating time steps (seconds) of floor immobility before triggering stroke alerts. |
| `IMMOBILITY_MOVEMENT_THRESHOLD` | `0.08` | Maximum coordinate shift ($L$) allowed to still be considered immobile. |
| `POST_FALL_ESCALATION_WINDOW` | `300.0` | Window (seconds) after a fall where immobility automatically escalates stroke risk. |
| `CONFIDENCE_THRESHOLD` | `0.55` | Minimum AI confidence score required to trigger system alerts. |
| `ALERT_COOLDOWN` | `60` | Minimum interval (seconds) between sending external alerts to prevent spam. |

---

## Web Dashboard

The system includes a modern Web Dashboard for remote monitoring without needing physical access to the host computer:

- **Access**: Open a web browser and navigate to `http://localhost:5000` (or the host's IP in the LAN).
- **Key Features**:
  1. **Live Video Feed**: Low-latency MJPEG stream displaying the skeletal overlay and risk HUD.
  2. **Dynamic Risk Badge**: Changes colors visually based on the risk level (NORMAL, LOW, MEDIUM, HIGH, CRITICAL).
  3. **System Telemetry**: Real-time updates on camera connection status, human detection, framerate (FPS), and uptime.
  4. **Recent Event History**: Automatically updates via AJAX, logging the timestamp, event type, severity, AI confidence, and descriptions.
  5. **Data Management & Export**: Includes functionality to export medical event logs to CSV/Excel formats.

---

## Limitations

1. **Academic Nature**: This is a student research project, not a certified medical device.
2. **Lighting Conditions**: MediaPipe Pose heavily relies on ambient lighting. Low light or strong backlighting will significantly degrade accuracy.
3. **Single-person Tracking**: The current architecture is optimized for a single person in the frame. Multiple moving subjects may confuse the landmark associations.
4. **Camera Angle**: For maximum accuracy, the camera should be mounted at a height of 2.0m - 2.5m, angled downwards to cover the entire floor area.

---

## Future Work

- [ ] **Deep Learning Spatio-Temporal Integration**: Apply ST-GCN (Spatial-Temporal Graph Convolutional Networks) for highly accurate complex movement recognition.
- [ ] **Multi-camera Tracking**: Fuse data from multiple cameras for full-house monitoring and automatic handoffs.
- [ ] **FAST Face Asymmetry Detection**: Integrate MediaPipe Face Mesh to detect early signs of facial drooping (a key stroke symptom).
- [ ] **Audio/Speech Analysis**: Incorporate microphone input to detect cries for help or loud impact sounds.
- [ ] **Mobile Application**: Develop a Flutter/React Native companion app for rich push notifications.

---

## License

This project is distributed under the **MIT License**. You are free to use, modify, and build upon this software for academic, research, and non-commercial purposes.
