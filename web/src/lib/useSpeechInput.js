import { useCallback, useEffect, useRef, useState } from "react";

// Safari and most Chrome versions still use the prefixed name.
const recogniser = () => window.SpeechRecognition ?? window.webkitSpeechRecognition;

const MESSAGES = {
  "not-allowed": "The microphone is blocked. Allow it for this site in the browser's settings.",
  // On an iPhone this usually means dictation is switched off.
  "service-not-allowed":
    "Speech recognition is switched off on this device or browser. Check that dictation is on.",
  "audio-capture": "No microphone was found.",
  "no-speech": "Nothing was heard. Press the mic and try again.",
  network: "The browser's speech service couldn't be reached.",
};

/**
 * Speech to text, done by the browser. Some browsers send the audio to their
 * maker to do it; Kairos only ever sees the words.
 *
 * `start({ onText, onError })` listens for one stretch of speech and calls
 * `onText` with everything heard so far, again each time that changes.
 * `stop` ends listening and still takes the last words. `cancel` ends it and
 * drops whatever has not arrived yet.
 */
export function useSpeechInput() {
  const [listening, setListening] = useState(false);
  // The recognition whose words still count, or null.
  const currentRef = useRef(null);

  const cancel = useCallback(() => {
    const recognition = currentRef.current;
    currentRef.current = null;
    recognition?.abort();
    setListening(false);
  }, []);

  const stop = useCallback(() => {
    currentRef.current?.stop();
    setListening(false);
  }, []);

  const start = useCallback(
    ({ onText, onError }) => {
      cancel();

      const Recogniser = recogniser();
      const recognition = new Recogniser();
      const isCurrent = () => currentRef.current === recognition;
      recognition.lang = navigator.language;
      recognition.interimResults = true;

      recognition.onresult = (event) => {
        if (!isCurrent()) return;
        const heard = Array.from(event.results, (result) => result[0].transcript);
        onText(heard.join("").trim());
      };
      recognition.onerror = (event) => {
        if (isCurrent() && event.error !== "aborted") {
          onError(MESSAGES[event.error] ?? "Speech input failed. Try again, or type instead.");
        }
      };
      recognition.onend = () => {
        if (!isCurrent()) return;
        currentRef.current = null;
        setListening(false);
      };

      currentRef.current = recognition;
      setListening(true);
      recognition.start();
    },
    [cancel],
  );

  // Leaving the page must not leave the microphone on.
  useEffect(() => cancel, [cancel]);

  return { supported: Boolean(recogniser()), listening, start, stop, cancel };
}
