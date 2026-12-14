const models = [
  { name: "openai/gpt-6-luna", effort: "low", label: "GPT-6 Luna · low" },
  { name: "openrouter/free", effort: "none", label: "OpenRouter Free · none" },
] as const;

export function ModelSelect({
  value,
  onChange,
}: {
  readonly value: string;
  readonly onChange: (value: string) => void;
}) {
  return (
    <label>
      Model
      <select
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        {models.map((entry) => (
          <option value={entry.name} key={entry.name}>
            {entry.label}
          </option>
        ))}
      </select>
    </label>
  );
}
