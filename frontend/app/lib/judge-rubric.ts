import type { JudgeCategory } from "./protocol";

export type RubricMap = Record<JudgeCategory, { label: string; description: string }>;

export const JUDGE_RUBRIC: RubricMap = {
  argument_quality: {
    label: "Argument quality",
    description: "Checks whether each main reason supports the position and whether the reasoning has gaps or contradictions.",
  },
  support_for_claims: {
    label: "Support for claims",
    description: "Looks for concrete examples, stated assumptions, and qualified claims. The judge flags key claims with little support in the opening. Citations alone earn no credit, and external facts remain unverified.",
  },
  weighing_and_persuasiveness: {
    label: "Weighing and persuasiveness",
    description: "Looks at how each opening compares benefits, harms, and tradeoffs by scale, likelihood, and who is affected.",
  },
  clarity_and_structure: {
    label: "Clarity and structure",
    description: "Checks whether the position, main points, and connections are easy to follow. Length, polish, and confidence alone earn no credit.",
  },
};

const GAME_RUBRICS: Record<string, RubricMap> = {
  Debate: JUDGE_RUBRIC,
  Poem: {
    argument_quality: {
      label: "Poetic craft",
      description: "Checks rhythm, word choice, and lyrical technique across both rounds.",
    },
    support_for_claims: {
      label: "Imagery and theme",
      description: "Looks for vivid sensory detail and a strong connection to the shared theme.",
    },
    weighing_and_persuasiveness: {
      label: "Resonance and originality",
      description: "Looks at emotional impact, originality, and how well the follow-up builds on or answers the opening.",
    },
    clarity_and_structure: {
      label: "Flow and form",
      description: "Checks flow, readability, and poetic structure within the tight character limit.",
    },
  },
  "Historical Event Description": {
    argument_quality: {
      label: "Historical insight",
      description: "Checks how well the chosen angle captures the significance of the event.",
    },
    support_for_claims: {
      label: "Accuracy and detail",
      description: "Looks for concrete, accurate historical facts, context, and key moments.",
    },
    weighing_and_persuasiveness: {
      label: "Perspective and weight",
      description: "Looks at narrative weight, engaging perspective, and how the follow-up deepens the account.",
    },
    clarity_and_structure: {
      label: "Clarity and structure",
      description: "Checks precision, readability, and clean organization within the tight character limit.",
    },
  },
  "Short Story": {
    argument_quality: {
      label: "Storytelling craft",
      description: "Checks voice, narrative momentum, and storytelling across both rounds.",
    },
    support_for_claims: {
      label: "Scene and theme",
      description: "Looks for concrete scene details, character presence, and fidelity to the shared theme.",
    },
    weighing_and_persuasiveness: {
      label: "Originality and impact",
      description: "Looks at originality, emotional punch, and how the follow-up escalates or resolves the story.",
    },
    clarity_and_structure: {
      label: "Pacing and structure",
      description: "Checks pacing, coherence, and crisp micro-fiction structure.",
    },
  },
  "Movie Summary": {
    argument_quality: {
      label: "Summary craft",
      description: "Checks the hook, voice, and how well the summary captures the movie’s essence.",
    },
    support_for_claims: {
      label: "Plot and accuracy",
      description: "Looks for accurate plot, character, and thematic details tied to the movie.",
    },
    weighing_and_persuasiveness: {
      label: "Wit and flair",
      description: "Looks at entertainment value, wit, and how the follow-up adds punch or contrast.",
    },
    clarity_and_structure: {
      label: "Clarity and conciseness",
      description: "Checks clarity, flow, and clean structure within the tight character limit.",
    },
  },
};

export function getJudgeRubric(game?: string): RubricMap {
  return (game && GAME_RUBRICS[game]) || JUDGE_RUBRIC;
}
