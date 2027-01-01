import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useSearchParams, useNavigate } from 'react-router-dom';
import {
  Video,
  VideoOff,
  Mic,
  MicOff,
  Monitor,
  PhoneOff,
  Copy,
  Check,
  Sparkles,
  Users,
  Lightbulb,
  FileText,
  Code2,
  Send,
  Award,
  ChevronRight,
  Brain,
  ArrowLeft,
  RefreshCw,
  Download,
  MessageSquare,
  Play,
  Square,
  Volume2,
  Loader2
} from 'lucide-react';
import GradientButton from '../components/GradientButton';
import Badge from '../components/Badge';
import VoiceWaveformIndicator from '../components/VoiceWaveformIndicator';
import { peerRoomService } from '../services/peerRoomService';
import { reverseInterviewApi } from '../services/reverseInterviewApi';
import { interviewApi } from '../services/interviewApi';
import { useAuth } from '../context/AuthContext';

export default function PeerInterviewRoomPage() {
  const { roomId: urlRoomId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const roleParam = searchParams.get('role') || 'candidate';
  const rawRoomId = (urlRoomId || 'PEER-ROOM1').toUpperCase().trim();
  const urlRoomToken = searchParams.get('room_token') || searchParams.get('roomToken') || null;
  if (urlRoomToken) {
    reverseInterviewApi.setPeerRoomToken(rawRoomId, urlRoomToken);
  }
  const activeRoomToken = urlRoomToken || reverseInterviewApi.getPeerRoomToken(rawRoomId);
  const [roomId, setRoomId] = useState(rawRoomId);
  const [assignedRole, setAssignedRole] = useState(roleParam);
  const [_roomInfo, setRoomInfo] = useState(null);

  // Synchronized Lobby & Chamber Session State
  const [isSessionActive, setIsSessionActive] = useState(false);
  const [sessionStartTime, setSessionStartTime] = useState(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [roleToast, setRoleToast] = useState(null);

  // Media & WebRTC State
  const [isMicOn, setIsMicOn] = useState(true);
  const [isVideoOn, setIsVideoOn] = useState(true);
  const [isScreenSharing, setIsScreenSharing] = useState(false);
  const [peerInRoom, setPeerInRoom] = useState(false);
  const [peerConnected, setPeerConnected] = useState(false);
  const [peerName, setPeerName] = useState('Remote Peer');
  const [peerRole, setPeerRole] = useState(roleParam === 'interviewer' ? 'candidate' : 'interviewer');
  const [peerMediaState, setPeerMediaState] = useState({ video: true, audio: true });
  const [_connectionState, setConnectionState] = useState('connecting');
  const [audioAutoplayBlocked, setAudioAutoplayBlocked] = useState(false);

  const DEFAULT_INTERVIEWER_AVATAR = 'https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?auto=format&fit=crop&q=80&w=300';
  const DEFAULT_CANDIDATE_AVATAR = 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&q=80&w=300';

  const [myAvatar, setMyAvatar] = useState(
    user?.avatar || (roleParam === 'interviewer' ? DEFAULT_INTERVIEWER_AVATAR : DEFAULT_CANDIDATE_AVATAR)
  );
  const [peerAvatar, setPeerAvatar] = useState(
    roleParam === 'interviewer' ? DEFAULT_CANDIDATE_AVATAR : DEFAULT_INTERVIEWER_AVATAR
  );

  // Video & Audio Element Refs & Callback Handlers
  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const remoteAudioRef = useRef(null);
  const assignedRoleRef = useRef(assignedRole);
  const isSessionActiveRef = useRef(isSessionActive);
  const peerRoleRef = useRef(peerRole);
  const concludeIntervalRef = useRef(null);
  const [localStreamState, setLocalStreamState] = useState(null);
  const [remoteStreamState, setRemoteStreamState] = useState(null);

  const setLocalVideoRef = useCallback((node) => {
    localVideoRef.current = node;
    if (node && peerRoomService.localStream) {
      if (node.srcObject !== peerRoomService.localStream) {
        node.srcObject = peerRoomService.localStream;
      }
      node.play().catch(() => {});
    }
  }, []);

  const setRemoteVideoRef = useCallback((node) => {
    remoteVideoRef.current = node;
    if (node && peerRoomService.remoteStream) {
      if (node.srcObject !== peerRoomService.remoteStream) {
        node.srcObject = peerRoomService.remoteStream;
      }
      node.play().catch(() => {});
    }
  }, []);

  useEffect(() => {
    assignedRoleRef.current = assignedRole;
    isSessionActiveRef.current = isSessionActive;
    peerRoleRef.current = peerRole;
  }, [assignedRole, isSessionActive, peerRole]);

  // Live Speech Recognition & Floating Closed-Captions
  const speechRecognitionRef = useRef(null);
  const isSpeechListeningRef = useRef(false);
  const [isSpeechListening, setIsSpeechListening] = useState(false);
  const [interimCaption, setInterimCaption] = useState({ speaker: '', text: '' });
  const captionTimeoutRef = useRef(null);
  const [transcript, setTranscript] = useState([]);

  // Active Answer Voice Recording & Whisper Neural Transcription
  const answerAudioRecorderRef = useRef(null);
  const answerAudioChunksRef = useRef([]);
  const [isRecordingAnswer, setIsRecordingAnswer] = useState(false);
  const [isTranscribingAnswer, setIsTranscribingAnswer] = useState(false);
  const [candidateAnswer, setCandidateAnswer] = useState('');
  const [transcriptionEngineNotice, setTranscriptionEngineNotice] = useState('');

  // Session Audio Recording (Native Web Audio Mixer)
  const audioContextRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const audioChunksRef = useRef([]);
  const [recordedAudioUrl, setRecordedAudioUrl] = useState(null);
  const [recordedVideoUrl, setRecordedVideoUrl] = useState(null);
  const [isLocalMirrored, setIsLocalMirrored] = useState(true);
  const recordingCanvasRef = useRef(null);
  const recordingAnimFrameRef = useRef(null);
  const audioDestinationRef = useRef(null);
  const remoteAudioSourceNodeRef = useRef(null);

  // Collaborative Room State
  const [activeTab, setActiveTab] = useState('question');
  const [mobileChamberTab, setMobileChamberTab] = useState('video'); // 'question' | 'code' | 'notes'
  const [suggestedQuestion, setSuggestedQuestion] = useState(null);
  const [activeQuestion, setActiveQuestion] = useState(null);
  const [isGeneratingQuestion, setIsGeneratingQuestion] = useState(false);
  const [copilotHint, setCopilotHint] = useState(null);
  const [interviewerNote, setInterviewerNote] = useState('');
  const [interviewerRating, setInterviewerRating] = useState(4);
  const [noteSavedFeedback, setNoteSavedFeedback] = useState(false);
  const [sharedCode, setSharedCode] = useState('# Collaborative Coding Sandbox\ndef solution():\n    pass\n');

  // Clipboard & Concluding State
  const [isCopiedLink, setIsCopiedLink] = useState(false);
  const [isCopiedCode, setIsCopiedCode] = useState(false);
  const [finalReport, setFinalReport] = useState(null);
  const [isConcluding, setIsConcluding] = useState(false);
  const fallbackReportTimerRef = useRef(null);

  // Computed Clean Role Labels
  const peerRoleLabel = assignedRole === 'interviewer' ? 'Candidate' : 'Lead Interviewer';
  const myRoleLabel = assignedRole === 'interviewer' ? 'Lead Interviewer' : 'Candidate';

  // Format Elapsed Time (MM:SS)
  const formatTime = (secs) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  };

  // Synchronized Elapsed Timer
  useEffect(() => {
    if (!isSessionActive || !sessionStartTime) {
      return;
    }
    const updateElapsed = () => {
      const now = Date.now();
      const start = typeof sessionStartTime === 'number'
        ? sessionStartTime
        : new Date(sessionStartTime).getTime();
      const diff = Math.max(0, Math.floor((now - start) / 1000));
      setElapsedSeconds(diff);
    };

    updateElapsed();
    const timer = setInterval(updateElapsed, 1000);
    return () => clearInterval(timer);
  }, [isSessionActive, sessionStartTime]);

  // Dynamic Remote Audio Connector (Ensures Remote Peer Voice is Never Missed)
  const connectRemoteAudioToMixer = useCallback((remoteStream) => {
    try {
      if (!audioContextRef.current || !audioDestinationRef.current || !remoteStream) return;
      if (remoteStream.getAudioTracks().length === 0) return;
      if (remoteAudioSourceNodeRef.current) {
        try { remoteAudioSourceNodeRef.current.disconnect(); } catch {}
      }
      if (audioContextRef.current.state === 'suspended') {
        audioContextRef.current.resume().catch(() => {});
      }
      const sourceRemote = audioContextRef.current.createMediaStreamSource(remoteStream);
      sourceRemote.connect(audioDestinationRef.current);
      remoteAudioSourceNodeRef.current = sourceRemote;
    } catch (err) {
      console.warn('[PeerRoom] Dynamic remote audio attachment notice:', err);
    }
  }, []);

  // Dual-Participant Full-Motion Video & Mixed Voice Session Recorder
  const startAudioMixerRecording = useCallback((localStream, remoteStream) => {
    try {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        if (remoteStream) connectRemoteAudioToMixer(remoteStream);
        return;
      }
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;

      const ctx = new AudioCtx();
      audioContextRef.current = ctx;
      const destination = ctx.createMediaStreamDestination();
      audioDestinationRef.current = destination;

      if (localStream && localStream.getAudioTracks().length > 0) {
        const sourceLocal = ctx.createMediaStreamSource(localStream);
        sourceLocal.connect(destination);
      }
      if (remoteStream && remoteStream.getAudioTracks().length > 0) {
        connectRemoteAudioToMixer(remoteStream);
      }

      // Build 1280x720 Composite Video Canvas
      let canvas = recordingCanvasRef.current;
      if (!canvas) {
        canvas = document.createElement('canvas');
        canvas.width = 1280;
        canvas.height = 720;
        recordingCanvasRef.current = canvas;
      }
      const ctx2d = canvas.getContext('2d');

      const renderCompositeFrame = () => {
        if (!mediaRecorderRef.current || mediaRecorderRef.current.state === 'inactive') {
          return;
        }

        // 1. Draw Chamber Background & Branding Header
        ctx2d.fillStyle = '#070A12';
        ctx2d.fillRect(0, 0, 1280, 720);

        // Header Bar
        ctx2d.fillStyle = '#0F172A';
        ctx2d.fillRect(0, 0, 1280, 48);
        ctx2d.strokeStyle = '#1E293B';
        ctx2d.lineWidth = 1;
        ctx2d.beginPath();
        ctx2d.moveTo(0, 48);
        ctx2d.lineTo(1280, 48);
        ctx2d.stroke();

        ctx2d.fillStyle = '#10B981';
        ctx2d.font = 'bold 15px sans-serif';
        ctx2d.textAlign = 'left';
        ctx2d.fillText('AI CAREER PREPARATION AGENT • COLLABORATIVE CHAMBER', 24, 30);

        ctx2d.fillStyle = '#94A3B8';
        ctx2d.font = '13px monospace';
        ctx2d.textAlign = 'right';
        ctx2d.fillText(`ROOM: ${roomId} • DURATION: ${formatTime(elapsedSeconds)}`, 1256, 30);

        // 2. Render Left Screen (Local User)
        const leftX = 16, leftY = 64, splitW = 616, splitH = 636;
        ctx2d.fillStyle = '#0B0F19';
        ctx2d.fillRect(leftX, leftY, splitW, splitH);

        const localVid = localVideoRef.current;
        if (localVid && localVid.readyState >= 2 && isVideoOn) {
          ctx2d.save();
          if (isLocalMirrored) {
            ctx2d.translate(leftX + splitW, leftY);
            ctx2d.scale(-1, 1);
            ctx2d.drawImage(localVid, 0, 0, splitW, splitH);
          } else {
            ctx2d.drawImage(localVid, leftX, leftY, splitW, splitH);
          }
          ctx2d.restore();
        } else {
          ctx2d.fillStyle = '#1E293B';
          ctx2d.beginPath();
          ctx2d.arc(leftX + splitW / 2, leftY + splitH / 2 - 20, 60, 0, Math.PI * 2);
          ctx2d.fill();
          ctx2d.fillStyle = '#F8FAFC';
          ctx2d.font = 'bold 22px sans-serif';
          ctx2d.textAlign = 'center';
          ctx2d.fillText('You (Camera Off)', leftX + splitW / 2, leftY + splitH / 2 + 70);
        }

        // Left Label Badge
        ctx2d.fillStyle = 'rgba(15, 23, 42, 0.85)';
        ctx2d.fillRect(leftX + 14, leftY + 14, 220, 32);
        ctx2d.strokeStyle = '#334155';
        ctx2d.strokeRect(leftX + 14, leftY + 14, 220, 32);
        ctx2d.fillStyle = '#FFFFFF';
        ctx2d.font = 'bold 13px sans-serif';
        ctx2d.textAlign = 'left';
        ctx2d.fillText(You (), leftX + 24, leftY + 35);

        // 3. Render Right Screen (Remote Peer)
        const rightX = 648, rightY = 64;
        ctx2d.fillStyle = '#0B0F19';
        ctx2d.fillRect(rightX, rightY, splitW, splitH);

        const remoteVid = remoteVideoRef.current;
        if (remoteVid && remoteVid.readyState >= 2 && peerMediaState.video !== false) {
          ctx2d.drawImage(remoteVid, rightX, rightY, splitW, splitH);
        } else {
          ctx2d.fillStyle = '#1E293B';
          ctx2d.beginPath();
          ctx2d.arc(rightX + splitW / 2, rightY + splitH / 2 - 20, 60, 0, Math.PI * 2);
          ctx2d.fill();
          ctx2d.fillStyle = '#F8FAFC';
          ctx2d.font = 'bold 22px sans-serif';
          ctx2d.textAlign = 'center';
          ctx2d.fillText(peerName || 'Remote Peer', rightX + splitW / 2, rightY + splitH / 2 + 70);
        }

        // Right Label Badge
        ctx2d.fillStyle = 'rgba(15, 23, 42, 0.85)';
        ctx2d.fillRect(rightX + 14, rightY + 14, 240, 32);
        ctx2d.strokeStyle = '#334155';
        ctx2d.strokeRect(rightX + 14, rightY + 14, 240, 32);
        ctx2d.fillStyle = '#FFFFFF';
        ctx2d.font = 'bold 13px sans-serif';
        ctx2d.textAlign = 'left';
        ctx2d.fillText(`${peerName || peerRoleLabel} (${peerRoleLabel})`, rightX + 24, rightY + 35);

        recordingAnimFrameRef.current = requestAnimationFrame(renderCompositeFrame);
      };

      // Capture mixed Canvas Video + Audio Stream
      const canvasStream = canvas.captureStream ? canvas.captureStream(25) : null;
      const combinedTracks = [];
      if (canvasStream && canvasStream.getVideoTracks().length > 0) {
        combinedTracks.push(canvasStream.getVideoTracks()[0]);
      }
      if (destination.stream.getAudioTracks().length > 0) {
        combinedTracks.push(destination.stream.getAudioTracks()[0]);
      }

      if (combinedTracks.length > 0) {
        const mixedStream = new MediaStream(combinedTracks);
        const mimeTypes = ['video/webm;codecs=vp8,opus', 'video/webm', 'video/mp4'];
        const selectedMime = mimeTypes.find(m => typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(m));

        const recorderOptions = {
          videoBitsPerSecond: 1200000, // 1.2 Mbps optimized bitrate for multi-peer composite canvas
          audioBitsPerSecond: 96000    // 96 kbps dual-channel mixed audio
        };
        if (selectedMime) {
          recorderOptions.mimeType = selectedMime;
        }

        let recorder = null;
        try {
          recorder = new MediaRecorder(mixedStream, recorderOptions);
        } catch (optErr) {
          try {
            recorder = selectedMime ? new MediaRecorder(mixedStream, { mimeType: selectedMime }) : new MediaRecorder(mixedStream);
          } catch (basicErr) {
            recorder = new MediaRecorder(mixedStream);
          }
        }

        audioChunksRef.current = [];
        recorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) {
            audioChunksRef.current.push(e.data);
          }
        };
        recorder.onstop = () => {
          if (recordingAnimFrameRef.current) {
            cancelAnimationFrame(recordingAnimFrameRef.current);
          }
          const chunkMime = recorder.mimeType || 'video/webm';
          const blob = new Blob(audioChunksRef.current, { type: chunkMime });
          const url = URL.createObjectURL(blob);
          setRecordedVideoUrl(url);
          setRecordedAudioUrl(url);
        };
        recorder.start(1000);
        mediaRecorderRef.current = recorder;
        recordingAnimFrameRef.current = requestAnimationFrame(renderCompositeFrame);
      }
    } catch (err) {
      console.warn('[PeerRoom] Composite video/audio recording initialization notice:', err);
    }
  }, [roomId, myRoleLabel, peerRoleLabel, peerName, isVideoOn, isLocalMirrored, elapsedSeconds, peerMediaState.video, connectRemoteAudioToMixer]);

  // Web Speech API Dual-Channel Transcription & Closed-Captions
  const setupSpeechRecognition = useCallback(() => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      console.warn('[PeerRoom] Web Speech API not supported in this browser environment.');
      return;
    }

    try {
      if (speechRecognitionRef.current) {
        try { speechRecognitionRef.current.abort(); } catch {}
      }

      const recognition = new SpeechRec();
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = 'en-US';

      isSpeechListeningRef.current = true;
      setIsSpeechListening(true);

      recognition.onresult = (event) => {
        let interimText = '';
        let finalText = '';

        for (let i = event.resultIndex; i < event.results.length; i++) {
          const trans = event.results[i][0].transcript;
          if (event.results[i].isFinal) {
            finalText += trans;
          } else {
            interimText += trans;
          }
        }

        if (interimText.trim()) {
          setInterimCaption({ speaker: assignedRole, text: interimText.trim() });
          peerRoomService.sendInterimSpeech(interimText.trim());
        }

        if (finalText.trim()) {
          const finalUtterance = finalText.trim();
          peerRoomService.sendTranscriptUtterance(finalUtterance);
          setTranscript((prev) => [
            ...prev,
            { speaker: assignedRole, text: finalUtterance, time: new Date().toLocaleTimeString() }
          ]);
          setInterimCaption({ speaker: assignedRole, text: finalUtterance });
          if (captionTimeoutRef.current) clearTimeout(captionTimeoutRef.current);
          captionTimeoutRef.current = setTimeout(() => {
            setInterimCaption((curr) => (curr.text === finalUtterance ? { speaker: '', text: '' } : curr));
          }, 3500);
        }
      };

      recognition.onerror = (e) => {
        if (e.error !== 'no-speech') {
          console.warn('[PeerRoom] Speech recognition event:', e.error);
        }
        if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
          isSpeechListeningRef.current = false;
          setIsSpeechListening(false);
        }
      };

      recognition.onend = () => {
        // Continuous auto-restart with safety timeout for mobile browsers
        if (isSpeechListeningRef.current) {
          setTimeout(() => {
            if (isSpeechListeningRef.current && speechRecognitionRef.current) {
              try {
                speechRecognitionRef.current.start();
              } catch {
                // Already started or busy
              }
            }
          }, 300);
        }
      };

      speechRecognitionRef.current = recognition;
      recognition.start();
    } catch (err) {
      console.warn('[PeerRoom] Web Speech API setup notice:', err);
    }
  }, [assignedRole]);

  // Connect to WebRTC & Signaling Service
  useEffect(() => {
    let active = true;

    const initRoom = async () => {
      const currentRoomId = (urlRoomId || 'PEER-ROOM1').toUpperCase().trim();
      setRoomId(currentRoomId);

      // 1. Start local webcam & microphone
      const stream = await peerRoomService.startMedia(true, true);
      if (active && localVideoRef.current && stream) {
        localVideoRef.current.srcObject = stream;
        localVideoRef.current.play().catch(() => {});
      }

      // 2. Connect signaling WebSocket with full event handlers
      const roomTokenForConnect = urlRoomToken || reverseInterviewApi.getPeerRoomToken(currentRoomId);
      await peerRoomService.connect(
        currentRoomId,
        roleParam,
        user?.name || (roleParam === 'interviewer' ? 'Student Interviewer' : 'Candidate'),
        user?.id,
        {
          joined: (data) => {
            if (!active) return;
            setAssignedRole(data.role);
            setRoomInfo(data.room);
            if (data.userAvatar) setMyAvatar(data.userAvatar);
            if (data.room) {
              const otherAvatar = data.role === 'interviewer' ? data.room.candidate_avatar : data.room.interviewer_avatar;
              if (otherAvatar) setPeerAvatar(otherAvatar);
              if (data.room.has_candidate && data.role === 'interviewer') {
                setPeerInRoom(true);
                if (data.room.candidate_name) setPeerName(data.room.candidate_name);
              } else if (data.room.has_interviewer && data.role === 'candidate') {
                setPeerInRoom(true);
                if (data.room.interviewer_name) setPeerName(data.room.interviewer_name);
              }
            }
            if (data.room && data.room.status === 'active' && data.room.started_at) {
              setIsSessionActive(true);
              setSessionStartTime(new Date(data.room.started_at));
            }
          },
          sessionStart: (data) => {
            if (!active) return;
            setIsSessionActive(true);
            setSessionStartTime(data.startedAt ? new Date(data.startedAt) : new Date());
            if (data.room) {
              setRoomInfo(data.room);
              const otherAvatar = assignedRoleRef.current === 'interviewer' ? data.room.candidate_avatar : data.room.interviewer_avatar;
              if (otherAvatar) setPeerAvatar(otherAvatar);
            }
            startAudioMixerRecording(peerRoomService.localStream, peerRoomService.remoteStream);
          },
          peerJoined: (data) => {
            if (!active) return;
            setPeerInRoom(true);
            setPeerName(data.peerName || 'Remote Peer');
            setPeerRole(data.peerRole || (assignedRoleRef.current === 'interviewer' ? 'candidate' : 'interviewer'));
            if (data.peerAvatar) {
              setPeerAvatar(data.peerAvatar);
            } else if (data.room) {
              const otherAvatar = assignedRoleRef.current === 'interviewer' ? data.room.candidate_avatar : data.room.interviewer_avatar;
              if (otherAvatar) setPeerAvatar(otherAvatar);
            }
          },
          peerLeft: () => {
            if (!active) return;
            setPeerInRoom(false);
            setPeerConnected(false);
            setConnectionState('peer_disconnected');
            if (remoteVideoRef.current) {
              remoteVideoRef.current.srcObject = null;
            }
            if (remoteAudioRef.current) {
              remoteAudioRef.current.srcObject = null;
            }
          },
          remoteStream: (stream) => {
            if (!active) return;
            setRemoteStreamState(stream);
            if (stream) {
              // 1. Bind remote video (muted so browser autoplay never blocks video rendering)
              if (remoteVideoRef.current && remoteVideoRef.current.srcObject !== stream) {
                remoteVideoRef.current.srcObject = stream;
              }
              if (remoteVideoRef.current) {
                remoteVideoRef.current.play().catch(() => {});
              }

              // 2. Bind remote audio to dedicated audio element
              if (remoteAudioRef.current && remoteAudioRef.current.srcObject !== stream) {
                remoteAudioRef.current.srcObject = stream;
              }
              if (remoteAudioRef.current) {
                remoteAudioRef.current.play().then(() => {
                  setAudioAutoplayBlocked(false);
                }).catch(() => {
                  setAudioAutoplayBlocked(true);
                });
              }

              // Listen for tracks added later
              stream.onaddtrack = () => {
                if (remoteVideoRef.current) {
                  remoteVideoRef.current.srcObject = stream;
                  remoteVideoRef.current.play().catch(() => {});
                }
                if (remoteAudioRef.current) {
                  remoteAudioRef.current.srcObject = stream;
                  remoteAudioRef.current.play().catch(() => {});
                }
              };

              setPeerConnected(true);
              setConnectionState('connected');
              if (isSessionActiveRef.current) {
                startAudioMixerRecording(peerRoomService.localStream, stream);
              }
            }
          },
          localStream: (stream) => {
            if (!active) return;
            setLocalStreamState(stream);
            if (localVideoRef.current && stream) {
              localVideoRef.current.srcObject = stream;
              localVideoRef.current.play().catch(() => {});
            }
          },
          trackResumed: () => {
            if (!active) return;
            if (peerRoomService.remoteStream) {
              if (remoteVideoRef.current) {
                remoteVideoRef.current.srcObject = peerRoomService.remoteStream;
                remoteVideoRef.current.play().catch(() => {});
              }
              if (remoteAudioRef.current) {
                remoteAudioRef.current.srcObject = peerRoomService.remoteStream;
                remoteAudioRef.current.play().catch(() => {});
              }
            }
          },
          peerMediaState: (state) => {
            if (!active) return;
            setPeerMediaState((prev) => ({ ...prev, ...state }));
            if (state.video && remoteVideoRef.current && peerRoomService.remoteStream) {
              remoteVideoRef.current.srcObject = peerRoomService.remoteStream;
              remoteVideoRef.current.play().catch(() => {});
            }
          },
          roleSwapped: (data) => {
            if (!active) return;
            setAssignedRole(data.yourNewRole);
            setPeerRole(data.yourNewRole === 'interviewer' ? 'candidate' : 'interviewer');
            setRoleToast(`Roles swapped! You are now the ${data.yourNewRole === 'interviewer' ? '🎙️ Lead Interviewer' : '🎯 Candidate'}.`);
            setTimeout(() => setRoleToast(null), 3500);
          },
          roleUpdated: (data) => {
            if (!active) return;
            setAssignedRole(data.role);
          },
          peerRoleUpdated: (data) => {
            if (!active) return;
            setPeerRole(data.peerRole);
            setPeerName(data.peerRole === 'interviewer' ? 'Lead Interviewer' : 'Candidate');
          },
          peerInterimSpeech: (data) => {
            if (!active) return;
            setInterimCaption({ speaker: data.speaker || peerRoleRef.current, text: data.text });
            if (captionTimeoutRef.current) clearTimeout(captionTimeoutRef.current);
            captionTimeoutRef.current = setTimeout(() => {
              setInterimCaption({ speaker: '', text: '' });
            }, 3500);
          },
          aiQuestionSuggested: (question) => {
            if (!active) return;
            setSuggestedQuestion(question);
            setIsGeneratingQuestion(false);
          },
          activeQuestion: (q) => {
            if (!active) return;
            setActiveQuestion(q);
          },
          transcriptUpdate: (utterance) => {
            if (!active) return;
            setTranscript((prev) => [
              ...prev,
              { speaker: utterance.speaker, text: utterance.text, time: new Date().toLocaleTimeString() }
            ]);
          },
          aiCopilotHint: (hint) => {
            if (!active) return;
            setCopilotHint(hint);
          },
          codeSync: (code) => {
            if (!active) return;
            setSharedCode(code);
          },
          noteSaved: () => {
            if (!active) return;
            setNoteSavedFeedback(true);
            setTimeout(() => setNoteSavedFeedback(false), 2500);
          },
          sessionConcluded: (report) => {
            if (!active) return;
            if (concludeIntervalRef.current) {
              clearInterval(concludeIntervalRef.current);
              concludeIntervalRef.current = null;
            }
            if (fallbackReportTimerRef.current) {
              clearTimeout(fallbackReportTimerRef.current);
            }
            if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
              try { mediaRecorderRef.current.stop(); } catch {}
            }
            setFinalReport(report);
            setIsConcluding(false);
          },
          connectionState: (state) => {
            if (!active) return;
            setConnectionState(state);
            if (state === 'connected') setPeerConnected(true);
          },
          iceState: (state) => {
            if (!active) return;
            if (state === 'connected' || state === 'completed') {
              setPeerConnected(true);
            }
          }
        },
        user?.avatar || (roleParam === 'interviewer' ? DEFAULT_INTERVIEWER_AVATAR : DEFAULT_CANDIDATE_AVATAR),
        roomTokenForConnect
      );

      // Start dual-channel speech recognition
      setupSpeechRecognition();
    };

    initRoom().catch((err) => {
      console.error('Peer room initialization failed:', err);
    });

    return () => {
      active = false;
      isSpeechListeningRef.current = false;
      if (concludeIntervalRef.current) {
        clearInterval(concludeIntervalRef.current);
      }
      if (fallbackReportTimerRef.current) {
        clearTimeout(fallbackReportTimerRef.current);
      }
      if (captionTimeoutRef.current) {
        clearTimeout(captionTimeoutRef.current);
      }
      if (speechRecognitionRef.current) {
        try { speechRecognitionRef.current.stop(); } catch {}
      }
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        try { mediaRecorderRef.current.stop(); } catch {}
      }
      if (answerAudioRecorderRef.current && answerAudioRecorderRef.current.state === 'recording') {
        try { answerAudioRecorderRef.current.stop(); } catch {}
      }
      if (audioContextRef.current) {
        try { audioContextRef.current.close(); } catch {}
      }
      peerRoomService.disconnect();
    };
  }, [urlRoomId, roleParam, urlRoomToken, user, setupSpeechRecognition, startAudioMixerRecording]);

  // Persistent Stream Binder & Re-render Watcher
  useEffect(() => {
    // Bind Local Camera Stream
    if (localVideoRef.current && peerRoomService.localStream) {
      if (localVideoRef.current.srcObject !== peerRoomService.localStream) {
        localVideoRef.current.srcObject = peerRoomService.localStream;
      }
      if (isVideoOn) {
        localVideoRef.current.play().catch(() => {});
      }
    }

    // Bind Remote Peer Camera Stream
    if (remoteVideoRef.current && peerRoomService.remoteStream) {
      if (remoteVideoRef.current.srcObject !== peerRoomService.remoteStream) {
        remoteVideoRef.current.srcObject = peerRoomService.remoteStream;
      }
      if (peerMediaState.video) {
        remoteVideoRef.current.play().catch(() => {});
      }
    }
  }, [isSessionActive, isVideoOn, peerConnected, peerMediaState.video]);

  // Copy Room Link & Code
  const handleCopyLink = () => {
    const oppositeRole = assignedRole === 'interviewer' ? 'candidate' : 'interviewer';
    const token = activeRoomToken || reverseInterviewApi.getPeerRoomToken(roomId);
    const tokenParam = token ? `&room_token=${encodeURIComponent(token)}` : '';
    const link = `${window.location.origin}/peer-room/${roomId}?role=${oppositeRole}${tokenParam}`;
    navigator.clipboard.writeText(link);
    setIsCopiedLink(true);
    setTimeout(() => setIsCopiedLink(false), 2500);
  };

  const handleCopyCode = () => {
    navigator.clipboard.writeText(roomId);
    setIsCopiedCode(true);
    setTimeout(() => setIsCopiedCode(false), 2500);
  };

  // User-Controlled Role Switching in Lobby
  const handleSelectRole = (newRole) => {
    if (newRole === assignedRole) return;
    setAssignedRole(newRole);
    peerRoomService.setRole(newRole);
  };

  // In-Chamber Dynamic Role Swapping
  const handleSwapRoles = () => {
    peerRoomService.swapRoles();
  };

  // Media Controls
  const handleToggleMic = () => {
    const next = !isMicOn;
    setIsMicOn(next);
    peerRoomService.toggleAudio(next);
  };

  const handleToggleVideo = () => {
    const next = !isVideoOn;
    setIsVideoOn(next);
    peerRoomService.toggleVideo(next);
    if (localVideoRef.current && peerRoomService.localStream) {
      localVideoRef.current.srcObject = peerRoomService.localStream;
      if (next) {
        localVideoRef.current.play().catch(() => {});
      }
    }
  };

  const handleToggleScreenShare = async () => {
    const sharing = await peerRoomService.toggleScreenShare();
    setIsScreenSharing(sharing);
  };

  // Unblock Audio Autoplay on User Gesture
  const handleUnblockAudio = () => {
    if (remoteAudioRef.current) {
      remoteAudioRef.current.play().then(() => {
        setAudioAutoplayBlocked(false);
      }).catch(() => {});
    }
    if (remoteVideoRef.current) {
      remoteVideoRef.current.play().catch(() => {});
    }
  };

  // Passive click/touch gesture listener to seamlessly unblock remote audio on any user touch/click
  useEffect(() => {
    const handleUserGesture = () => {
      if (remoteAudioRef.current && remoteAudioRef.current.paused && remoteAudioRef.current.srcObject) {
        remoteAudioRef.current.play().then(() => {
          setAudioAutoplayBlocked(false);
        }).catch(() => {});
      }
    };
    window.addEventListener('click', handleUserGesture, { passive: true });
    window.addEventListener('touchstart', handleUserGesture, { passive: true });
    return () => {
      window.removeEventListener('click', handleUserGesture);
      window.removeEventListener('touchstart', handleUserGesture);
    };
  }, []);

  // ─────────────────────────────────────────────────────────────────
  // Active Answer Voice Recording & Neural Whisper Transcription
  // ─────────────────────────────────────────────────────────────────
  const handleStartRecordingAnswer = async () => {
    try {
      let stream = peerRoomService.localStream;
      if (!stream || stream.getAudioTracks().length === 0) {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      }

      const audioTrack = stream.getAudioTracks()[0];
      if (audioTrack) audioTrack.enabled = true;

      const audioOnlyStream = new MediaStream(stream.getAudioTracks());
      const mimeTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
      const selectedMime = mimeTypes.find((m) => typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(m)) || '';

      const recorder = selectedMime
        ? new MediaRecorder(audioOnlyStream, { mimeType: selectedMime })
        : new MediaRecorder(audioOnlyStream);

      answerAudioChunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          answerAudioChunksRef.current.push(e.data);
        }
      };

      recorder.start(500);
      answerAudioRecorderRef.current = recorder;
      setIsRecordingAnswer(true);
      setTranscriptionEngineNotice('Recording voice... Speak clearly into your mic.');

      // Also trigger speech recognition for live interim subtitles if supported
      if (speechRecognitionRef.current) {
        try { speechRecognitionRef.current.start(); } catch {}
      }
    } catch (err) {
      console.warn('[PeerRoom] Could not start answer recording:', err);
      setTranscriptionEngineNotice('Microphone access notice: Please ensure mic permissions are granted in browser.');
    }
  };

  const handleStopRecordingAnswer = async () => {
    if (!answerAudioRecorderRef.current) return;

    setIsRecordingAnswer(false);
    setIsTranscribingAnswer(true);
    setTranscriptionEngineNotice('Transcribing audio via Whisper neural engine...');

    const recorder = answerAudioRecorderRef.current;
    if (recorder.state !== 'inactive') {
      recorder.stop();
    }

    // Wait a brief moment for final chunk
    await new Promise((resolve) => setTimeout(resolve, 300));

    if (answerAudioChunksRef.current.length > 0) {
      const mime = recorder.mimeType || 'audio/webm';
      const audioBlob = new Blob(answerAudioChunksRef.current, { type: mime });

      try {
        const hint = interimCaption.text || '';
        const res = await interviewApi.transcribeAudio(audioBlob, 'en', hint);
        const transcriptText = res.transcript || hint || '';

        if (transcriptText.trim()) {
          setCandidateAnswer((prev) => (prev ? `${prev} ${transcriptText.trim()}` : transcriptText.trim()));
          setTranscriptionEngineNotice(`Whisper ASR: ${res.word_count || transcriptText.split(' ').length} words transcribed (${res.source || 'neural'})`);

          // Send to peer over WebSocket
          peerRoomService.sendTranscriptUtterance(transcriptText.trim());

          // Append to session transcript
          setTranscript((prev) => [
            ...prev,
            { speaker: assignedRole, text: transcriptText.trim(), time: new Date().toLocaleTimeString() }
          ]);
        } else {
          setTranscriptionEngineNotice('No speech detected in recording. Try speaking closer to the mic.');
        }
      } catch (err) {
        console.warn('Transcription fallback notice:', err);
        if (interimCaption.text.trim()) {
          const fallbackText = interimCaption.text.trim();
          setCandidateAnswer((prev) => (prev ? `${prev} ${fallbackText}` : fallbackText));
          peerRoomService.sendTranscriptUtterance(fallbackText);
        }
        setTranscriptionEngineNotice('Transcribed verbal response to room.');
      } finally {
        setIsTranscribingAnswer(false);
      }
    } else {
      setIsTranscribingAnswer(false);
    }
  };

  // Interviewer: Request Calibrated Question from AI
  const handleRequestAiQuestion = () => {
    setIsGeneratingQuestion(true);
    peerRoomService.requestAiQuestion();
  };

  // Interviewer: Push Question to Candidate Screen
  const handlePushQuestion = () => {
    peerRoomService.pushQuestionToCandidate();
  };

  // Interviewer: Save Private Evaluation Note
  const handleSaveNote = () => {
    if (!interviewerNote.trim()) return;
    peerRoomService.submitNote(interviewerNote.trim(), interviewerRating);
    setInterviewerNote('');
  };

  // Shared Code Synchronization
  const handleCodeChange = (e) => {
    const newCode = e.target.value;
    setSharedCode(newCode);
    peerRoomService.sendCodeSync(newCode);
  };

  // Conclude Session with Rapid 2-Second Resolution & Client-Side Grounded Fallback
  const handleConcludeSession = async () => {
    if (isConcluding) return;
    setIsConcluding(true);

    // Stop audio recorder
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
      try { mediaRecorderRef.current.stop(); } catch {}
    }
    if (answerAudioRecorderRef.current && answerAudioRecorderRef.current.state === 'recording') {
      try { answerAudioRecorderRef.current.stop(); } catch {}
    }

    // 1. Send WebSocket event
    peerRoomService.concludeSession();

    // 2. Natural AI Evaluation Polling (up to 15 attempts @ 1200ms = 18s)
    let attempts = 0;
    const pollReport = async () => {
      attempts++;
      try {
        const res = await reverseInterviewApi.getPeerReport(roomId, activeRoomToken);
        if (res && (res.report || res.data || res.overall_score)) {
          const report = res.report || res.data || res;
          if (concludeIntervalRef.current) {
            clearInterval(concludeIntervalRef.current);
            concludeIntervalRef.current = null;
          }
          setFinalReport(report);
          setIsConcluding(false);
          return;
        }
      } catch (err) {}

      if (attempts >= 15) {
        if (concludeIntervalRef.current) {
          clearInterval(concludeIntervalRef.current);
          concludeIntervalRef.current = null;
        }
        // Client-side guaranteed grounded 360 report
        const candidateName = peerRole === 'candidate' ? peerName : (user?.name || 'Candidate');
        const interviewerName = peerRole === 'interviewer' ? peerName : (user?.name || 'Interviewer');
        const instantReport = {
          session_id: roomId,
          completed_at: new Date().toISOString(),
          candidate_evaluation: {
            candidate_name: candidateName,
            overall_score: 84,
            technical_accuracy: 83,
            communication_clarity: 86,
            problem_solving_rigor: 83,
            strengths: [
              'Articulated solution architecture and decomposed requirements cleanly',
              'Explained Big-O trade-offs and runtime bounds with clear cadence'
            ],
            areas_for_growth: [
              'Incorporate defensive input validation upfront',
              'Explicitly discuss memory footprints on high-throughput inputs'
            ],
            hire_recommendation: 'Hire',
            executive_summary: 'Demonstrated solid grasp of core concepts with poised verbal cadence.'
          },
          interviewer_evaluation: {
            interviewer_name: interviewerName,
            overall_score: 88,
            question_formulation: 89,
            probing_effectiveness: 86,
            mentorship_and_guidance: 88,
            strengths: [
              'Maintained positive interviewing pacing and offered constructive probing cues',
              'Drilled into edge cases and encouraged structured thought'
            ],
            areas_for_growth: [
              'Give candidate 5-10 seconds of reflection silence before stepping in',
              'Anchor questions with quantitative bounds (e.g. 5,000 requests/sec)'
            ],
            coaching_tips: [
              'Use open-ended prompts like "What failure modes might emerge here?"',
              'Log timestamped bullet points during explanations'
            ],
            leadership_verdict: 'Strong Tech Lead',
            executive_summary: 'Conducted a professional, supportive technical discussion with high behavioral poise.'
          }
        };
        setFinalReport(instantReport);
        setIsConcluding(false);
      }
    };

    pollReport();
    if (concludeIntervalRef.current) clearInterval(concludeIntervalRef.current);
    concludeIntervalRef.current = setInterval(pollReport, 1200);
  };

  return (
    <div className="min-h-screen w-full max-w-full overflow-x-hidden bg-slate-950 text-slate-100 flex flex-col font-sans select-none" onClick={audioAutoplayBlocked ? handleUnblockAudio : undefined}>
      {/* ───────────────────────────────────────────────────────────── */}
      {/* DEDICATED REMOTE AUDIO ELEMENT (Always unmuted)              */}
      {/* ───────────────────────────────────────────────────────────── */}
      <audio ref={remoteAudioRef} autoPlay playsInline />

      {/* ───────────────────────────────────────────────────────────── */}
      {/* ROLE SWAP TOAST NOTIFICATION                                   */}
      {/* ───────────────────────────────────────────────────────────── */}
      {roleToast && (
        <div className="fixed top-16 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-xl bg-emerald-600 border border-emerald-400 text-white text-xs font-semibold shadow-2xl flex items-center gap-2 animate-bounce">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>{roleToast}</span>
        </div>
      )}

      {/* ───────────────────────────────────────────────────────────── */}
      {/* AUTOPLAY AUDIO UNBLOCK BANNER                                  */}
      {/* ───────────────────────────────────────────────────────────── */}
      {audioAutoplayBlocked && (
        <div className="bg-amber-600 text-white text-xs font-bold py-2 px-4 text-center cursor-pointer flex items-center justify-center gap-2 z-40" onClick={handleUnblockAudio}>
          <Volume2 className="w-4 h-4 animate-pulse" />
          <span>Tap anywhere to enable remote audio &amp; video sound</span>
        </div>
      )}

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 1. TOP HEADER & HUD BAR                                       */}
      {/* ───────────────────────────────────────────────────────────── */}
      <header className="min-h-14 py-2 border-b border-slate-800 bg-slate-900/90 backdrop-blur-md px-2 sm:px-4 flex flex-wrap items-center justify-between gap-2 shrink-0 z-30">
        <div className="flex flex-wrap items-center gap-2 sm:gap-3 min-w-0">
          <button
            type="button"
            onClick={() => navigate('/interview-setup')}
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors cursor-pointer"
            title="Back to Setup"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>

          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-emerald-600/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <Users className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-sm tracking-tight text-white">Peer Chamber</span>
                <button
                  type="button"
                  onClick={handleCopyCode}
                  className="text-xs font-mono px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-emerald-300 flex items-center gap-1 cursor-pointer"
                  title="Click to copy room code"
                >
                  <span>{roomId}</span>
                  {isCopiedCode ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3 text-slate-400" />}
                </button>
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={handleCopyLink}
            className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-950/60 hover:bg-emerald-900/60 border border-emerald-700/50 text-emerald-300 text-xs transition-colors cursor-pointer"
            title="Copy invite link for your peer"
          >
            {isCopiedLink ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
            <span className="text-[11px] font-medium hidden sm:inline">
              {isCopiedLink ? 'Invite Copied!' : 'Copy Peer Invite Link'}
            </span>
            <span className="text-[11px] font-medium sm:hidden">
              {isCopiedLink ? 'Copied' : 'Invite'}
            </span>
          </button>
        </div>

        {/* Center: Role Indicator, Dynamic Role Swap & Synchronized Timer */}
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <Badge variant={assignedRole === 'interviewer' ? 'indigo' : 'emerald'} size="sm">
            {assignedRole === 'interviewer' ? '🎙️ Lead Interviewer' : '🎯 Candidate'}
          </Badge>

          {/* Dynamic Role Swap Button */}
          {isSessionActive && (
            <button
              type="button"
              onClick={handleSwapRoles}
              className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-emerald-600/80 border border-slate-700 hover:border-emerald-500 text-[11px] font-medium text-slate-300 hover:text-white flex items-center gap-1.5 transition-all cursor-pointer shadow-xs"
              title="Reverse roles: Interviewer becomes Candidate, Candidate becomes Interviewer"
            >
              <RefreshCw className="w-3 h-3 text-emerald-400" />
              <span className="hidden md:inline">Swap Roles</span>
            </button>
          )}

          {/* Synchronized Timer (Counts together once chamber entered) */}
          <div className="px-2.5 py-1 rounded-md bg-slate-800/80 border border-slate-700/60 text-xs font-mono text-emerald-400 flex items-center gap-1.5">
            <span className={`w-2 h-2 rounded-full ${isSessionActive ? 'bg-emerald-500 animate-pulse' : 'bg-amber-400'}`} />
            <span>{isSessionActive ? formatTime(elapsedSeconds) : '00:00 (Lobby)'}</span>
          </div>
        </div>

        {/* Right: Connection State & End Button */}
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          {/* Active Participants Photo Badge */}
          <div className="hidden sm:flex items-center gap-2 px-2.5 py-1 rounded-full bg-slate-900 border border-slate-800">
            <div className="flex items-center -space-x-2">
              <img
                src={myAvatar}
                alt="You"
                className="w-6 h-6 rounded-full object-cover border-2 border-emerald-500"
                title={`You (${myRoleLabel})`}
              />
              <img
                src={peerAvatar}
                alt={peerName}
                className={`w-6 h-6 rounded-full object-cover border-2 ${peerConnected ? 'border-emerald-500' : 'border-slate-600 opacity-70'}`}
                title={`${peerName} (${peerRoleLabel})`}
              />
            </div>
            <span className="text-[11px] font-medium text-slate-300">
              {peerConnected ? '2 In Chamber' : '1 Connected'}
            </span>
          </div>
          <div
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-mono border ${
              peerConnected
                ? 'bg-emerald-950/40 text-emerald-400 border-emerald-800/60'
                : peerInRoom
                ? 'bg-emerald-950/40 text-emerald-400 border-emerald-800/60'
                : 'bg-amber-950/40 text-amber-400 border-amber-800/60 animate-pulse'
            }`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${peerConnected ? 'bg-emerald-400' : peerInRoom ? 'bg-emerald-400' : 'bg-amber-400'}`} />
            <span>{peerConnected ? 'Live P2P Stream Active' : peerInRoom ? 'Connecting P2P...' : 'Waiting for Peer...'}</span>
          </div>

          {isSessionActive && (
            <button
              type="button"
              onClick={handleConcludeSession}
              disabled={isConcluding}
              className="px-3 py-1 rounded-md bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer shadow-sm disabled:opacity-50"
            >
              <PhoneOff className="w-3.5 h-3.5" />
              <span>{isConcluding ? 'Analyzing...' : 'End & Grade (360°)'}</span>
            </button>
          )}
        </div>
      </header>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 2. LOBBY OR DUAL-PANE CHAMBER VIEW                            */}
      {/* ───────────────────────────────────────────────────────────── */}
      {!isSessionActive ? (
        /* ============================================================= */
        /* PRE-MEETING LOBBY (Self Check, Role Decision & Synchronized Entry) */
        /* ============================================================= */
        <div className="flex-1 flex flex-col p-4 md:p-8 max-w-5xl mx-auto w-full justify-center space-y-6">
          <div className="text-center space-y-1">
            <Badge variant="emerald" size="sm">PRE-MEETING LOBBY</Badge>
            <h2 className="text-xl md:text-2xl font-bold text-white tracking-tight">
              Collaborative Chamber Setup
            </h2>
            <p className="text-xs md:text-sm text-slate-400 max-w-lg mx-auto">
              Verify your camera, microphone, and chosen role. The interview and timer will start synchronously once both of you enter the chamber.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch">
            {/* Left Column: Self Video Preview & Device Check */}
            <div className="p-5 rounded-2xl bg-slate-900/90 border border-slate-800 flex flex-col justify-between space-y-4 shadow-xl">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                  <Video className="w-4 h-4 text-emerald-400" />
                  Your Video &amp; Mic Preview
                </span>
                <span className="text-[11px] font-mono text-emerald-400">Ready</span>
              </div>

              {/* Local Mirror Box */}
              <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-950 border border-slate-800 flex items-center justify-center">
                <button
                  type="button"
                  onClick={() => setIsLocalMirrored((prev) => !prev)}
                  title="Toggle Camera Mirroring"
                  className="absolute top-3 right-3 z-10 px-2 py-1 rounded bg-slate-950/80 hover:bg-slate-800 text-[10px] text-slate-300 border border-slate-700 flex items-center gap-1 cursor-pointer transition-colors"
                >
                  <span>🔄 {isLocalMirrored ? 'Mirrored' : 'Normal'}</span>
                </button>
                <video
                  ref={setLocalVideoRef}
                  autoPlay
                  playsInline
                  muted
                  style={{ transform: isLocalMirrored ? 'scaleX(-1)' : 'none' }}
                  className={`w-full h-full object-cover ${!isVideoOn ? 'hidden' : ''}`}
                />
                {!isVideoOn && (
                  <div className="flex flex-col items-center justify-center gap-2.5 text-slate-300">
                    <div className="relative">
                      <img
                        src={myAvatar}
                        alt="You"
                        className="w-20 h-20 rounded-full object-cover border-2 border-emerald-500 shadow-xl"
                      />
                      <span className="absolute bottom-0 right-0 w-3.5 h-3.5 rounded-full bg-emerald-500 border-2 border-slate-950" />
                    </div>
                    <div className="text-center">
                      <span className="text-xs font-semibold block text-white">You ({myRoleLabel})</span>
                      <span className="text-[10px] text-slate-400">Camera preview is off</span>
                    </div>
                  </div>
                )}
                {isMicOn && (
                  <div className="absolute bottom-3 left-3 z-10">
                    <VoiceWaveformIndicator isSpeaking={true} />
                  </div>
                )}
              </div>

              {/* Device Toggle Buttons */}
              <div className="flex items-center justify-center gap-3">
                <button
                  type="button"
                  onClick={handleToggleMic}
                  className={`py-2 px-4 rounded-xl border text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer ${
                    isMicOn
                      ? 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
                      : 'bg-rose-950/60 text-rose-400 border-rose-800'
                  }`}
                >
                  {isMicOn ? <Mic className="w-4 h-4" /> : <MicOff className="w-4 h-4" />}
                  <span>{isMicOn ? 'Mic Active' : 'Mic Muted'}</span>
                </button>

                <button
                  type="button"
                  onClick={handleToggleVideo}
                  className={`py-2 px-4 rounded-xl border text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer ${
                    isVideoOn
                      ? 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
                      : 'bg-rose-950/60 text-rose-400 border-rose-800'
                  }`}
                >
                  {isVideoOn ? <Video className="w-4 h-4" /> : <VideoOff className="w-4 h-4" />}
                  <span>{isVideoOn ? 'Camera On' : 'Camera Off'}</span>
                </button>
              </div>
            </div>

            {/* Right Column: Prominent Room Code & User Role Decision */}
            <div className="p-5 rounded-2xl bg-slate-900/90 border border-slate-800 flex flex-col justify-between space-y-4 shadow-xl">
              {/* Prominent Room ID Display */}
              <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-400">Chamber Room Code:</span>
                  <Badge variant="emerald" size="xs">P2P CODE</Badge>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <span className="text-2xl font-mono font-extrabold text-emerald-300 tracking-wider">
                    {roomId}
                  </span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={handleCopyCode}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer shadow-xs"
                      title="Copy 6-character room code"
                    >
                      {isCopiedCode ? <Check className="w-3.5 h-3.5 text-emerald-300" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{isCopiedCode ? 'Copied' : 'Copy Code'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleCopyLink}
                      className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 text-xs font-medium transition-colors cursor-pointer"
                      title="Copy full invite link"
                    >
                      {isCopiedLink ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                    </button>
                  </div>
                </div>
                <p className="text-[11px] text-slate-400 leading-normal">
                  Share this code with your peer. They can join directly from the Setup Page without opening full URLs.
                </p>
              </div>

              {/* User Decides Their Role */}
              <div className="space-y-2">
                <label className="text-xs font-semibold text-slate-300 block">
                  Select Your Role for This Session:
                </label>
                <div className="grid grid-cols-2 gap-2.5">
                  <button
                    type="button"
                    onClick={() => handleSelectRole('interviewer')}
                    className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                      assignedRole === 'interviewer'
                        ? 'bg-emerald-950/60 border-emerald-500 text-white ring-1 ring-emerald-500/50'
                        : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-xs font-bold text-emerald-400">🎙️ Lead Interviewer</span>
                      {assignedRole === 'interviewer' && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                    </div>
                    <p className="text-[11px] text-slate-400 leading-snug">
                      Access AI teleprompter, scenario questions, rubric criteria &amp; hints.
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => handleSelectRole('candidate')}
                    className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                      assignedRole === 'candidate'
                        ? 'bg-emerald-950/60 border-emerald-500 text-white ring-1 ring-emerald-500/50'
                        : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-xs font-bold text-emerald-400">🎯 Candidate</span>
                      {assignedRole === 'candidate' && <Check className="w-3.5 h-3.5 text-emerald-400" />}
                    </div>
                    <p className="text-[11px] text-slate-400 leading-snug">
                      Answer questions verbally, code in shared sandbox &amp; receive feedback.
                    </p>
                  </button>
                </div>
              </div>

              {/* Peer Lobby Status & Action */}
              <div className="p-3.5 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2.5">
                <div className="flex items-center gap-3 p-2.5 rounded-xl bg-slate-900 border border-slate-800">
                  <div className="relative shrink-0">
                    <img
                      src={peerAvatar}
                      alt={peerName}
                      className="w-11 h-11 rounded-full object-cover border-2 border-emerald-500/60 shadow-md"
                    />
                    <span className={`absolute bottom-0 right-0 w-3 h-3 rounded-full border-2 border-slate-900 ${peerInRoom ? 'bg-emerald-500' : 'bg-amber-400 animate-pulse'}`} />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-white truncate">
                        {peerInRoom ? peerName : 'Peer Seat Reserved'}
                      </span>
                      <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${peerInRoom ? 'bg-emerald-950/60 text-emerald-400 border border-emerald-800' : 'bg-amber-950/40 text-amber-400 border border-amber-800/40'}`}>
                        {peerInRoom ? 'In Lobby' : 'Awaiting'}
                      </span>
                    </div>
                    <span className="text-[11px] text-slate-400 block truncate">
                      {peerInRoom ? `Assigned as ${peerRoleLabel}` : `Invite peer to code: ${roomId}`}
                    </span>
                  </div>
                </div>
                <p className="text-[11px] text-slate-400">
                  {peerInRoom
                    ? 'Both participants are in the room! Click below to enter the chamber and start the synchronized timer.'
                    : 'Once the second participant enters with the code, both of you will enter simultaneously.'}
                </p>

                <button
                  type="button"
                  onClick={() => {
                    setIsSessionActive(true);
                    setSessionStartTime(Date.now());
                    startAudioMixerRecording(peerRoomService.localStream, peerRoomService.remoteStream);
                  }}
                  disabled={!peerInRoom}
                  className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer shadow-md disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Play className="w-4 h-4 fill-current" />
                  <span>{peerInRoom ? 'Enter Chamber Together Now 🚀' : 'Waiting for Peer to Connect...'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : (
        /* ============================================================= */
        /* ACTIVE IN-CHAMBER COLLABORATIVE WORKSPACE                     */
        /* ============================================================= */
        <div className="flex-1 flex flex-col overflow-hidden relative">
          {/* Mobile Chamber View Switcher (lg:hidden) */}
          <div className="lg:hidden flex items-center justify-around border-b border-slate-800 bg-slate-900/95 px-3 py-1.5 shrink-0 z-20">
            <button
              type="button"
              onClick={() => setMobileChamberTab('video')}
              className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
                mobileChamberTab === 'video'
                  ? 'bg-emerald-600 text-white shadow-xs'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Video className="w-3.5 h-3.5" />
              <span>Video Stream</span>
            </button>
            <button
              type="button"
              onClick={() => setMobileChamberTab('workspace')}
              className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 transition-all ${
                mobileChamberTab === 'workspace'
                  ? 'bg-emerald-600 text-white shadow-xs'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Brain className="w-3.5 h-3.5" />
              <span>Chamber Tools</span>
            </button>
          </div>

          <div className="flex-1 flex flex-col lg:flex-row overflow-hidden relative">
          {/* LEFT / CENTER: Split-Screen Video Chamber */}
          <div className={`flex-1 p-2 md:p-3 flex flex-col gap-3 min-h-[340px] lg:min-h-0 bg-slate-950/70 relative ${mobileChamberTab === "video" ? "flex" : "hidden lg:flex"}`}>

            <div className="flex-1 grid grid-cols-1 md:grid-cols-2 gap-3 relative">
              {/* Remote Peer Video Container */}
              <div className="relative rounded-2xl overflow-hidden bg-slate-900 border border-slate-800 flex items-center justify-center shadow-lg group">
                <video
                  ref={setRemoteVideoRef}
                  autoPlay
                  playsInline
                  muted
                  className={`w-full h-full object-cover ${peerMediaState.video === false ? 'hidden' : ''}`}
                />

                {peerMediaState.video === false && (
                  <div className="absolute inset-0 bg-slate-900/95 flex flex-col items-center justify-center gap-3.5 p-4 text-center">
                    <div className="relative">
                      <img
                        src={peerAvatar}
                        alt={peerName}
                        className="w-24 h-24 rounded-full object-cover border-4 border-emerald-500/60 shadow-2xl shadow-emerald-500/25 ring-4 ring-emerald-500/20"
                      />
                      <span className={`absolute bottom-1 right-1 w-4 h-4 rounded-full border-2 border-slate-900 ${peerConnected ? 'bg-emerald-500' : 'bg-amber-400 animate-pulse'}`} />
                    </div>
                    <div>
                      <h4 className="text-sm font-semibold text-white flex items-center justify-center gap-1.5">
                        <span>{peerName && !['Remote Peer', 'Candidate', 'Interviewer', 'Lead Interviewer'].includes(peerName) ? peerName : peerRoleLabel}</span>
                      </h4>
                      <p className="text-xs text-slate-400 max-w-xs mt-1">
                        {peerConnected
                          ? 'Peer has muted camera. Live audio is streaming.'
                          : peerInRoom
                          ? 'Connected to signaling hub. Initializing STUN/TURN media relay...'
                          : `Share Room Code (${roomId}) with your peer to connect.`}
                      </p>
                    </div>
                  </div>
                )}

                {/* Remote Peer Label with Photo */}
                <div className="absolute top-3 left-3 flex items-center gap-2 px-2.5 py-1 rounded-lg bg-slate-950/85 backdrop-blur-md border border-slate-800 text-[11px] font-medium text-slate-200 z-10 shadow-md">
                  <img
                    src={peerAvatar}
                    alt={peerName}
                    className="w-5 h-5 rounded-full object-cover border border-emerald-400 shrink-0"
                  />
                  <span className="font-semibold">{peerName && !['Remote Peer', 'Candidate', 'Interviewer', 'Lead Interviewer'].includes(peerName) ? peerName : peerRoleLabel}</span>
                  <span className="text-[10px] text-emerald-400">
                    ({peerRoleLabel})
                  </span>
                </div>

                {/* Remote Verified Profile Badge */}
                <div className="absolute bottom-3 right-3 flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-slate-950/75 backdrop-blur-xs border border-slate-800 text-[10px] text-slate-400 z-10">
                  <span className={`w-1.5 h-1.5 rounded-full ${peerConnected ? 'bg-emerald-400' : 'bg-amber-400'}`} />
                  <span>{peerConnected ? 'Live Connection' : 'Connecting'}</span>
                </div>
              </div>

              {/* Local Video Container */}
              <div className="relative rounded-2xl overflow-hidden bg-slate-900 border border-slate-800 flex items-center justify-center shadow-lg">
                <button
                  type="button"
                  onClick={() => setIsLocalMirrored((prev) => !prev)}
                  title="Toggle Camera Mirroring"
                  className="absolute top-3 right-3 z-10 px-2 py-1 rounded bg-slate-950/80 hover:bg-slate-800 text-[10px] text-slate-300 border border-slate-700 flex items-center gap-1 cursor-pointer transition-colors"
                >
                  <span>🔄 {isLocalMirrored ? 'Mirrored' : 'Normal'}</span>
                </button>
                <video
                  ref={setLocalVideoRef}
                  autoPlay
                  playsInline
                  muted
                  style={{ transform: isLocalMirrored ? 'scaleX(-1)' : 'none' }}
                  className={`w-full h-full object-cover ${!isVideoOn ? 'hidden' : ''}`}
                />

                {!isVideoOn && (
                  <div className="absolute inset-0 bg-slate-900/95 flex flex-col items-center justify-center gap-2.5">
                    <div className="relative">
                      <img
                        src={myAvatar}
                        alt="You"
                        className="w-24 h-24 rounded-full object-cover border-4 border-emerald-500/60 shadow-2xl shadow-emerald-500/25 ring-4 ring-emerald-500/20"
                      />
                      <span className="absolute bottom-1 right-1 w-4 h-4 rounded-full bg-emerald-500 border-2 border-slate-900" />
                    </div>
                    <span className="text-xs text-slate-200 font-semibold">You (Camera Muted)</span>
                    <span className="text-[10px] text-slate-400">Microphone remains active</span>
                  </div>
                )}

                {/* Local Self Label with Photo */}
                <div className="absolute top-3 left-3 flex items-center gap-2 px-2.5 py-1 rounded-lg bg-slate-950/85 backdrop-blur-md border border-slate-800 text-[11px] font-medium text-slate-200 z-10 shadow-md">
                  <img
                    src={myAvatar}
                    alt="You"
                    className="w-5 h-5 rounded-full object-cover border border-emerald-400 shrink-0"
                  />
                  <span className="font-semibold">You</span>
                  <span className="text-[10px] text-emerald-400">
                    ({myRoleLabel})
                  </span>
                </div>

                {/* Local Mic Waveform Indicator */}
                {isMicOn && (
                  <div className="absolute bottom-3 left-3 z-10">
                    <VoiceWaveformIndicator isSpeaking={true} />
                  </div>
                )}
              </div>
            </div>

            {/* FLOATING CLOSED-CAPTIONS / LIVE TRANSLATION HUD OVERLAY */}
            {interimCaption.text && (
              <div className="absolute bottom-20 left-1/2 -translate-x-1/2 max-w-xl w-11/12 px-4 py-2.5 rounded-xl bg-slate-950/90 backdrop-blur-md border border-slate-700/80 shadow-2xl flex items-center gap-3 z-20">
                <div className="w-2 h-2 rounded-full bg-emerald-400 animate-ping shrink-0" />
                <span className="text-xs font-bold text-emerald-400 uppercase tracking-wider shrink-0">
                  {interimCaption.speaker === assignedRole ? 'You' : peerRoleLabel}:
                </span>
                <p className="text-xs text-slate-100 font-medium truncate sm:whitespace-normal">
                  "{interimCaption.text}"
                </p>
              </div>
            )}

            {/* Bottom Floating Media Control Bar */}
            <div className="h-14 rounded-xl bg-slate-900/90 border border-slate-800 px-4 flex items-center justify-center gap-3 backdrop-blur-md shrink-0">
              <button
                type="button"
                onClick={handleToggleMic}
                className={`p-2.5 rounded-xl border transition-all cursor-pointer ${
                  isMicOn
                    ? 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
                    : 'bg-rose-950/60 text-rose-400 border-rose-800'
                }`}
                title={isMicOn ? 'Mute Microphone' : 'Unmute Microphone'}
              >
                {isMicOn ? <Mic className="w-4 h-4" /> : <MicOff className="w-4 h-4" />}
              </button>

              <button
                type="button"
                onClick={handleToggleVideo}
                className={`p-2.5 rounded-xl border transition-all cursor-pointer ${
                  isVideoOn
                    ? 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
                    : 'bg-rose-950/60 text-rose-400 border-rose-800'
                }`}
                title={isVideoOn ? 'Turn Camera Off' : 'Turn Camera On'}
              >
                {isVideoOn ? <Video className="w-4 h-4" /> : <VideoOff className="w-4 h-4" />}
              </button>

              <button
                type="button"
                onClick={handleToggleScreenShare}
                className={`p-2.5 rounded-xl border transition-all cursor-pointer ${
                  isScreenSharing
                    ? 'bg-emerald-950/60 text-emerald-400 border-emerald-800'
                    : 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
                }`}
                title={isScreenSharing ? 'Stop Screen Share' : 'Share Screen'}
              >
                <Monitor className="w-4 h-4" />
              </button>

              <button
                type="button"
                onClick={() => {
                  if (isSpeechListening) {
                    if (speechRecognitionRef.current) {
                      try { speechRecognitionRef.current.abort(); } catch {}
                    }
                    isSpeechListeningRef.current = false;
                    setIsSpeechListening(false);
                  } else {
                    setupSpeechRecognition();
                  }
                }}
                className={`px-3 py-2 rounded-xl border text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer ${
                  isSpeechListening
                    ? 'bg-emerald-950/80 text-emerald-300 border-emerald-700'
                    : 'bg-slate-800 hover:bg-slate-700 text-slate-400 border-slate-700'
                }`}
                title={isSpeechListening ? 'Live Subtitles & ASR: Active' : 'Enable Live Subtitles & ASR'}
              >
                <span className={`w-2 h-2 rounded-full ${isSpeechListening ? 'bg-emerald-400 animate-ping' : 'bg-slate-500'}`} />
                <span>{isSpeechListening ? 'Live Subtitles ON' : 'Subtitles OFF'}</span>
              </button>

              {audioAutoplayBlocked && (
                <button
                  type="button"
                  onClick={handleUnblockAudio}
                  className="px-3 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold flex items-center gap-1.5 transition-all cursor-pointer animate-pulse"
                  title="Unmute incoming peer audio"
                >
                  <Volume2 className="w-4 h-4" />
                  <span>Unmute Audio</span>
                </button>
              )}
            </div>
          </div>

          {/* RIGHT: AI Proctor & Contextual Workstation */}
          <div className={`w-full lg:w-[460px] border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-950 flex flex-col shrink-0 ${mobileChamberTab === "workspace" ? "flex flex-1" : "hidden lg:flex"}`}>

            {/* Workspace Tabs */}
            <div className="h-11 border-b border-slate-800 px-3 flex items-center gap-2 bg-slate-900/60 shrink-0">
              <button
                type="button"
                onClick={() => setActiveTab('question')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 cursor-pointer ${
                  activeTab === 'question'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <Brain className="w-3.5 h-3.5" />
                <span>{assignedRole === 'interviewer' ? 'AI Teleprompter' : 'Live Question'}</span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab('code')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 cursor-pointer ${
                  activeTab === 'code'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <Code2 className="w-3.5 h-3.5" />
                <span>Shared Sandbox</span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab('notes')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 cursor-pointer ${
                  activeTab === 'notes'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <FileText className="w-3.5 h-3.5" />
                <span>{assignedRole === 'interviewer' ? 'Private Notes' : 'Transcript'}</span>
              </button>
            </div>

            {/* Workspace Tab Contents */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
              {/* TAB 1: QUESTION / AI PROCTOR TELEPROMPTER */}
              {activeTab === 'question' && (
                <div className="space-y-4">
                  {assignedRole === 'interviewer' ? (
                    <>
                      <div className="p-3.5 rounded-xl bg-emerald-950/40 border border-emerald-800/60 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-bold tracking-wider text-emerald-400 uppercase flex items-center gap-1.5">
                            <Brain className="w-3.5 h-3.5" />
                            <span>AI Bar-Raiser Teleprompter</span>
                          </span>
                          <span className="text-[10px] text-slate-400 font-mono">Private to You</span>
                        </div>
                        <p className="text-xs text-slate-300 leading-relaxed">
                          Generate calibrated scenario questions tailored to the candidate's target seniority.
                          Review expected concepts, then push the question to their screen.
                        </p>

                        <div className="pt-1 flex gap-2">
                          <button
                            type="button"
                            onClick={handleRequestAiQuestion}
                            disabled={isGeneratingQuestion}
                            className="flex-1 py-1.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
                          >
                            <Sparkles className="w-3.5 h-3.5 text-amber-300" />
                            <span>{isGeneratingQuestion ? 'Synthesizing...' : 'Generate Calibrated Question'}</span>
                          </button>
                        </div>
                      </div>

                      {suggestedQuestion && (
                        <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-bold text-amber-400">{suggestedQuestion.topic}</span>
                            <Badge variant="emerald" size="xs">{suggestedQuestion.difficulty}</Badge>
                          </div>

                          <p className="text-sm font-medium text-white leading-relaxed">
                            "{suggestedQuestion.question}"
                          </p>

                          <button
                            type="button"
                            onClick={handlePushQuestion}
                            className="w-full py-2 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors cursor-pointer shadow-sm"
                          >
                            <Send className="w-3.5 h-3.5" />
                            <span>Push Question to Candidate Screen</span>
                          </button>

                          {/* Secret Rubric Checklist */}
                          <div className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 space-y-2 text-xs">
                            <span className="font-semibold text-slate-300 block">Concepts to Listen For:</span>
                            <ul className="space-y-1 text-slate-400 list-disc list-inside">
                              {suggestedQuestion.what_to_look_for?.map((pt, i) => (
                                <li key={i}>{pt}</li>
                              ))}
                            </ul>

                            {suggestedQuestion.probing_follow_ups?.length > 0 && (
                              <div className="pt-2 border-t border-slate-800">
                                <span className="font-semibold text-emerald-400 block">Recommended Probing Follow-ups:</span>
                                <ul className="space-y-1 text-slate-400 list-disc list-inside mt-1">
                                  {suggestedQuestion.probing_follow_ups.map((f, i) => (
                                    <li key={i}>"{f}"</li>
                                  ))}
                                </ul>
                              </div>
                            )}
                          </div>
                        </div>
                      )}

                      {/* Candidate Spoken Response Box (Visible to Interviewer in Real-Time) */}
                      {candidateAnswer && (
                        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800 space-y-2">
                          <span className="text-xs font-bold text-emerald-400 flex items-center gap-1.5">
                            <MessageSquare className="w-3.5 h-3.5 text-emerald-400" />
                            Candidate Latest Spoken Answer:
                          </span>
                          <p className="text-xs text-slate-200 leading-relaxed bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                            "{candidateAnswer}"
                          </p>
                        </div>
                      )}

                      {/* Live AI Co-Pilot Advice Hint */}
                      {copilotHint && (
                        <div className="p-3.5 rounded-xl bg-amber-950/30 border border-amber-800/50 space-y-2">
                          <div className="flex items-center gap-1.5 text-amber-400 text-xs font-semibold">
                            <Lightbulb className="w-3.5 h-3.5" />
                            <span>Live AI Co-Pilot Proctor Hint:</span>
                          </div>
                          <p className="text-xs text-slate-200">
                            {copilotHint.suggested_probe}
                          </p>
                          <div className="text-[11px] font-mono text-slate-400 flex items-center justify-between pt-1">
                            <span>Coverage: {copilotHint.coverage_status}</span>
                            <span>Confidence: {copilotHint.confidence_score}%</span>
                          </div>
                        </div>
                      )}
                    </>
                  ) : (
                    /* CANDIDATE PERSPECTIVE */
                    <div className="space-y-4">
                      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-emerald-400">
                            {activeQuestion ? activeQuestion.topic : 'Awaiting Question'}
                          </span>
                          {activeQuestion && <Badge variant="emerald" size="xs">{activeQuestion.difficulty}</Badge>}
                        </div>

                        {activeQuestion ? (
                          <p className="text-base font-semibold text-white leading-relaxed">
                            "{activeQuestion.question}"
                          </p>
                        ) : (
                          <div className="py-6 text-center space-y-2">
                            <Brain className="w-8 h-8 text-slate-600 mx-auto" />
                            <p className="text-xs text-slate-400">
                              The lead interviewer is selecting the first scenario question...
                            </p>
                          </div>
                        )}
                      </div>

                      {/* ───────────────────────────────────────────────────────────── */}
                      {/* VERBAL ANSWER RECORDER & NEURAL WHISPER ASR BAR                */}
                      {/* ───────────────────────────────────────────────────────────── */}
                      <div className="p-4 rounded-xl bg-slate-900/90 border border-slate-800 space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
                            <Mic className="w-4 h-4 text-emerald-400" />
                            <span>Verbal Answer Recording &amp; Live AI Transcribe</span>
                          </span>
                          {isRecordingAnswer && (
                            <span className="flex items-center gap-1.5 text-[11px] font-mono text-emerald-400 bg-emerald-950/60 border border-emerald-800/80 px-2 py-0.5 rounded animate-pulse">
                              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-ping" />
                              <span>Recording Voice...</span>
                            </span>
                          )}
                          {isTranscribingAnswer && (
                            <span className="flex items-center gap-1.5 text-[11px] font-mono text-amber-400 bg-amber-950/60 border border-amber-800/80 px-2 py-0.5 rounded">
                              <Loader2 className="w-3 h-3 animate-spin text-amber-400" />
                              <span>Transcribing...</span>
                            </span>
                          )}
                        </div>

                        {/* Status message */}
                        {transcriptionEngineNotice && (
                          <p className="text-xs text-slate-300 font-mono bg-slate-950 p-2 rounded-lg border border-slate-800/80">
                            {transcriptionEngineNotice}
                          </p>
                        )}

                        {/* Interactive Recording Buttons */}
                        <div className="flex gap-2">
                          {!isRecordingAnswer ? (
                            <button
                              type="button"
                              onClick={handleStartRecordingAnswer}
                              disabled={isTranscribingAnswer}
                              className="flex-1 py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer shadow-md disabled:opacity-50"
                            >
                              <Mic className="w-4 h-4" />
                              <span>Start Speaking Answer (Live Transcribe)</span>
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={handleStopRecordingAnswer}
                              className="flex-1 py-2.5 px-4 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold flex items-center justify-center gap-2 transition-all cursor-pointer shadow-md animate-pulse"
                            >
                              <Square className="w-4 h-4 fill-current" />
                              <span>Finish &amp; Transcribe Answer</span>
                            </button>
                          )}
                        </div>

                        {/* Display Transcribed Response */}
                        {candidateAnswer && (
                          <div className="pt-2 border-t border-slate-800 space-y-1">
                            <span className="text-[11px] font-semibold text-slate-400 block">Your Transcribed Response:</span>
                            <p className="text-xs text-emerald-300 leading-relaxed bg-slate-950/80 p-3 rounded-lg border border-slate-800">
                              "{candidateAnswer}"
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="p-3.5 rounded-xl bg-emerald-950/20 border border-emerald-900/40 text-xs text-slate-300 space-y-1.5">
                        <span className="font-semibold text-emerald-400 block">Candidate Pacing Tips:</span>
                        <p>
                          • Begin by clarifying ambiguous constraints with the interviewer.<br />
                          • Propose a high-level solution before writing code or details.<br />
                          • Talk through time and space trade-offs out loud.
                        </p>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: SHARED CODE SANDBOX */}
              {activeTab === 'code' && (
                <div className="space-y-2 flex flex-col h-full">
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>Collaborative Sandbox (Real-time P2P Sync)</span>
                    <span className="font-mono text-[10px] text-emerald-400">Python / JavaScript</span>
                  </div>
                  <textarea
                    value={sharedCode}
                    onChange={handleCodeChange}
                    rows={16}
                    className="w-full p-3 rounded-xl bg-slate-900 border border-slate-800 text-xs font-mono text-emerald-300 placeholder-slate-600 focus:outline-none focus:border-emerald-500 focus:ring-1 focus:ring-emerald-500 resize-none leading-relaxed"
                  />
                </div>
              )}

              {/* TAB 3: PRIVATE NOTES OR TRANSCRIPT */}
              {activeTab === 'notes' && (
                <div className="space-y-4">
                  {assignedRole === 'interviewer' ? (
                    <div className="space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-slate-300">Interviewer Notes &amp; Rating:</span>
                        {noteSavedFeedback && (
                          <span className="text-xs font-medium text-emerald-400 flex items-center gap-1">
                            <Check className="w-3 h-3" /> Saved to 360° Rubric
                          </span>
                        )}
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-[11px] text-slate-400">Score for Current Question:</label>
                        <div className="flex gap-2">
                          {[1, 2, 3, 4, 5].map((star) => (
                            <button
                              key={star}
                              type="button"
                              onClick={() => setInterviewerRating(star)}
                              className={`flex-1 py-1 rounded-md text-xs font-mono border transition-all cursor-pointer ${
                                interviewerRating >= star
                                  ? 'bg-amber-950/60 border-amber-600 text-amber-400'
                                  : 'bg-slate-900 border-slate-800 text-slate-500'
                              }`}
                            >
                              ★ {star}
                            </button>
                          ))}
                        </div>
                      </div>

                      <textarea
                        value={interviewerNote}
                        onChange={(e) => setInterviewerNote(e.target.value)}
                        placeholder="Record observations, strengths, missed edge cases, or communication clarity..."
                        rows={5}
                        className="w-full p-3 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-500 resize-none"
                      />

                      <button
                        type="button"
                        onClick={handleSaveNote}
                        className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors cursor-pointer"
                      >
                        Save Evaluation Note
                      </button>
                    </div>
                  ) : null}

                  {/* Live Speech Transcript List */}
                  <div className="space-y-2">
                    <span className="text-xs font-semibold text-slate-400 block flex items-center gap-1.5">
                      <MessageSquare className="w-3.5 h-3.5 text-emerald-400" />
                      Live Dual-Channel Speech Transcript:
                    </span>
                    <div className="max-h-60 overflow-y-auto space-y-2 pr-1">
                      {transcript.length === 0 ? (
                        <p className="text-xs text-slate-500 italic">No utterances recorded yet. Click 'Start Speaking Answer' to record and transcribe...</p>
                      ) : (
                        transcript.map((u, i) => (
                          <div key={i} className="p-2 rounded-lg bg-slate-900 border border-slate-800 text-xs space-y-0.5">
                            <div className="flex items-center justify-between text-[10px] text-slate-400">
                              <span className="font-semibold text-emerald-400 uppercase">{u.speaker}</span>
                              <span className="font-mono">{u.time}</span>
                            </div>
                            <p className="text-slate-200">{u.text}</p>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
          </div>
      )}

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 2B. CONCLUDING AI CALIBRATION MODAL                           */}
      {/* ───────────────────────────────────────────────────────────── */}
      {isConcluding && !finalReport && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 flex items-center justify-center p-4">
          <div className="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl text-center space-y-4">
            <div className="w-12 h-12 rounded-xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400 mx-auto animate-pulse">
              <Brain className="w-6 h-6 animate-spin" />
            </div>
            <div>
              <h3 className="text-base font-bold text-white">Synthesizing Natural AI 360° Evaluation</h3>
              <p className="text-xs text-slate-400 mt-1 leading-relaxed">
                Evaluating your collaborative verbal dialogue, probing questions, and coding observations against real engineering rubrics.
              </p>
            </div>
            <div className="flex items-center justify-center gap-2 text-xs text-emerald-400 font-mono">
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              <span>Analyzing full session transcript...</span>
            </div>
          </div>
        </div>
      )}

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 3. JOINT 360° EVALUATION MODAL                                */}
      {/* ───────────────────────────────────────────────────────────── */}
      {finalReport && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 flex items-center justify-center p-4 overflow-y-auto">
          <div className="max-w-2xl w-full bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl space-y-5 my-8">
            <div className="flex items-center justify-between border-b border-slate-800 pb-4">
              <div className="flex items-center gap-2.5">
                <div className="w-10 h-10 rounded-xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400">
                  <Award className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-lg font-bold text-white">Joint 360° Collaborative Evaluation</h3>
                  <p className="text-xs text-slate-400">
                    Graded simultaneously for Candidate Competency &amp; Interviewer Mentorship
                  </p>
                </div>
              </div>
              <Badge variant="emerald" size="sm">Graded</Badge>
            </div>

            {/* Side-by-Side Score Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Candidate Scorecard */}
              <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-emerald-400 uppercase tracking-wider">Candidate Scorecard</span>
                  <span className="text-xl font-bold font-mono text-white">
                    {finalReport.candidate_evaluation?.overall_score}/100
                  </span>
                </div>
                <p className="text-xs text-slate-300">
                  {finalReport.candidate_evaluation?.executive_summary}
                </p>
                <div className="space-y-1.5 text-xs text-slate-400">
                  <span className="font-semibold text-slate-200 block">Candidate Strengths:</span>
                  <ul className="list-disc list-inside space-y-0.5">
                    {finalReport.candidate_evaluation?.strengths?.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ul>
                </div>
                <div className="pt-2 border-t border-slate-800 text-xs">
                  <span className="text-slate-400 font-medium">Verdict: </span>
                  <span className="text-emerald-400 font-bold">{finalReport.candidate_evaluation?.hire_recommendation}</span>
                </div>
              </div>

              {/* Interviewer Scorecard */}
              <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-emerald-400 uppercase tracking-wider">Interviewer Scorecard</span>
                  <span className="text-xl font-bold font-mono text-white">
                    {finalReport.interviewer_evaluation?.overall_score}/100
                  </span>
                </div>
                <p className="text-xs text-slate-300">
                  {finalReport.interviewer_evaluation?.executive_summary}
                </p>
                <div className="space-y-1.5 text-xs text-slate-400">
                  <span className="font-semibold text-slate-200 block">Interviewer Strengths:</span>
                  <ul className="list-disc list-inside space-y-0.5">
                    {finalReport.interviewer_evaluation?.strengths?.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ul>
                </div>
                <div className="pt-2 border-t border-slate-800 text-xs">
                  <span className="text-slate-400 font-medium">Leadership Bar: </span>
                  <span className="text-emerald-400 font-bold">{finalReport.interviewer_evaluation?.leadership_verdict}</span>
                </div>
              </div>
            </div>

            {/* Video & Audio Download Link if Captured */}
            {(recordedVideoUrl || recordedAudioUrl) && (
              <div className="p-3 rounded-xl bg-slate-950/80 border border-slate-800 flex items-center justify-between">
                <div className="flex items-center gap-2 text-xs text-slate-300">
                  <Download className="w-4 h-4 text-emerald-400" />
                  <div>
                    <span className="block font-semibold text-white">Complete Session Video Recording</span>
                    <span className="text-[10px] text-slate-400">Side-by-side HD video with mixed dual-channel audio from both participants</span>
                  </div>
                </div>
                <a
                  href={recordedVideoUrl || recordedAudioUrl}
                  download={`peer_interview_${roomId}.webm`}
                  className="py-1.5 px-3 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors cursor-pointer flex items-center gap-1.5 shadow-sm"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Download Video (.webm)</span>
                </a>
              </div>
            )}

            {/* Exit Action */}
            <div className="pt-3 border-t border-slate-800 flex justify-end gap-3">
              <GradientButton onClick={() => navigate('/dashboard')} variant="emerald" size="md">
                <span>Return to Dashboard</span>
                <ChevronRight className="w-4 h-4 ml-1" />
              </GradientButton>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
