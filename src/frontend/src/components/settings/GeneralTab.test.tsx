import { fireEvent, render, screen, within } from "@testing-library/react";
import GeneralTab from "./GeneralTab";

const speechTiming = {
    pauseThreshold: 1,
    phraseTimeLimit: 10,
    nonSpeakingDuration: 0.5,
};

test("selects Kore for a legacy Google Cloud voice and offers Gemini voices", () => {
    const settings = { ttsEngine: "litellm", ttsVoice: "en-US-Standard-A" };
    const setSettings = jest.fn();

    render(<GeneralTab
        settings={settings}
        setSettings={setSettings}
        detectedProvider="google"
        speechTiming={speechTiming}
        onSpeechTimingChange={jest.fn()}
    />);

    const select = screen.getByRole("combobox", { name: "Voice" });
    expect(select).toHaveValue("Kore");
    expect(within(select).queryByRole("option", { name: /Standard/ })).not.toBeInTheDocument();
    fireEvent.change(select, { target: { value: "Puck" } });
    expect(setSettings).toHaveBeenCalledWith({ ...settings, ttsVoice: "Puck" });
});

test("leaves the selected OpenAI voice unchanged", () => {
    render(<GeneralTab
        settings={{ ttsEngine: "litellm", ttsVoice: "onyx" }}
        setSettings={jest.fn()}
        detectedProvider="openai"
        speechTiming={speechTiming}
        onSpeechTimingChange={jest.fn()}
    />);

    const select = screen.getByRole("combobox", { name: "Voice" });
    expect(select).toHaveValue("onyx");
    expect(within(select).queryByRole("option", { name: "Kore" })).not.toBeInTheDocument();
});
