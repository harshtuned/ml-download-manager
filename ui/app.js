/**
 * ML Download Organizer - Interactive Frontend Engine
 */

// Simulated Presets for the playground
const SIM_PRESETS = [
  {
    name: "GATE FLAT PYQ",
    filename: "GATE_2024_FLAT_pyqs_solved.pdf",
    content: "GATE 2024 Computer Science & IT. Formal Languages and Automata Theory previous year question paper solutions. Deterministic finite automata state minimization, regular expressions, context free grammars, pumping lemma, Turing machines.",
    dest: "A:/GATE27/FLAT/PYQs",
    score: 0.948,
    aliasesFound: ["flat -> formal languages and automata theory", "pyq -> previous year question paper exam"]
  },
  {
    name: "Transformer Paper",
    filename: "attention_is_all_you_need_transformer.pdf",
    content: "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks. We propose the Transformer, a model architecture eschewing recurrence and relying entirely on an attention mechanism to draw global dependencies.",
    dest: "A:/ML Projects/Deep Learning/Papers",
    score: 0.924,
    aliasesFound: ["transformer -> attention deep learning", "ml -> machine learning"]
  },
  {
    name: "Machine Learning Notes",
    filename: "lecture5_gradient_descent_optimization.pdf",
    content: "Lecture notes on convex optimization, stochastic gradient descent (SGD), Adam optimizer learning rate decay, backpropagation through loss landscapes in deep learning.",
    dest: "A:/ML Projects/Machine Learning/Notes",
    score: 0.886,
    aliasesFound: ["ml -> machine learning"]
  },
  {
    name: "Bank Statement",
    filename: "hdfc_bank_statement_sep_2026.pdf",
    content: "Account Statement for period 01-Sep-2026 to 30-Sep-2026. Account number ending in 4920. Total credits, salary deposit, merchant debits, closing balance.",
    dest: "A:/Documents/Finance/Statements",
    score: 0.892,
    aliasesFound: ["statement -> finance bank account"]
  },
  {
    name: "Custom File",
    filename: "operating_system_deadlock_bankers_algorithm.pdf",
    content: "Operating Systems Chapter 7: Deadlock avoidance and detection. Banker's algorithm for resource allocation, resource-allocation graph, mutual exclusion, hold and wait.",
    dest: "A:/GATE27/Operating Systems/Notes",
    score: 0.915,
    aliasesFound: ["os -> operating systems"]
  }
];

let activePresetIndex = 0;
let isSimulating = false;
let lastSimulatedFile = null;

// Initialize on DOM load
document.addEventListener("DOMContentLoaded", () => {
  generateConfigJson();
  checkBackendStatus();
});

// Switch Hero Comparison View
function toggleComparisonView(view) {
  const afterBtn = document.getElementById("tab-after-btn");
  const beforeBtn = document.getElementById("tab-before-btn");
  const afterView = document.getElementById("view-after");
  const beforeView = document.getElementById("view-before");

  if (view === "after") {
    afterBtn.classList.add("active");
    beforeBtn.classList.remove("active");
    afterView.classList.remove("hidden");
    beforeView.classList.add("hidden");
  } else {
    beforeBtn.classList.add("active");
    afterBtn.classList.remove("active");
    beforeView.classList.remove("hidden");
    afterView.classList.add("hidden");
  }
}

// Load a preset into the simulator form
function loadSimulatorPreset(index) {
  activePresetIndex = index;
  const preset = SIM_PRESETS[index];

  // Update pills UI
  const pills = document.querySelectorAll(".preset-btn");
  pills.forEach((p, idx) => {
    if (idx === index) p.classList.add("active");
    else p.classList.remove("active");
  });

  if (preset) {
    document.getElementById("sim-filename").value = preset.filename;
    document.getElementById("sim-content").value = preset.content;
    runSimulation();
  }
}

// Slider updates
function updateSimSlider(type, val) {
  if (type === "threshold") {
    document.getElementById("val-sim-threshold").innerText = parseFloat(val).toFixed(2);
  } else if (type === "weight") {
    document.getElementById("val-sim-weight").innerText = parseFloat(val).toFixed(2);
  }
  // Re-run simulation with new params
  runSimulation();
}

// Run the interactive routing simulation
function runSimulation() {
  if (isSimulating) return;
  isSimulating = true;

  const filename = document.getElementById("sim-filename").value.trim() || "untitled_file.pdf";
  const content = document.getElementById("sim-content").value.trim();
  const threshold = parseFloat(document.getElementById("sim-threshold").value);
  const weight = parseFloat(document.getElementById("sim-weight").value);

  // Preset match or fallback
  let destFolder = "A:/GATE27/General";
  let baseScore = 0.85;

  const currentPreset = SIM_PRESETS[activePresetIndex];
  if (currentPreset && currentPreset.filename.toLowerCase() === filename.toLowerCase()) {
    destFolder = currentPreset.dest;
    baseScore = currentPreset.score;
  } else {
    // Dynamic rule calculation based on text
    const lower = (filename + " " + content).toLowerCase();
    if (lower.includes("gate") || lower.includes("flat") || lower.includes("automata")) {
      destFolder = "A:/GATE27/FLAT/PYQs";
      baseScore = 0.93;
    } else if (lower.includes("transformer") || lower.includes("attention") || lower.includes("neural") || lower.includes("model")) {
      destFolder = "A:/ML Projects/Deep Learning/Papers";
      baseScore = 0.91;
    } else if (lower.includes("bank") || lower.includes("statement") || lower.includes("tax") || lower.includes("invoice")) {
      destFolder = "A:/Documents/Finance/Statements";
      baseScore = 0.89;
    } else if (lower.includes("machine learning") || lower.includes("gradient") || lower.includes("optimization")) {
      destFolder = "A:/ML Projects/Machine Learning/Notes";
      baseScore = 0.87;
    } else {
      destFolder = "A:/Documents/Unsorted";
      baseScore = 0.44; // Below threshold test!
    }
  }

  // Adjust score slightly based on sliders
  const finalScore = Math.min(0.99, Math.max(0.2, baseScore * (0.85 + (weight * 0.2))));

  // Animate pipeline steps sequentially
  const step1 = document.getElementById("pipe-step-1");
  const step2 = document.getElementById("pipe-step-2");
  const step3 = document.getElementById("pipe-step-3");
  const step4 = document.getElementById("pipe-step-4");

  const steps = [step1, step2, step3, step4];
  steps.forEach(s => {
    s.classList.remove("active", "done");
  });

  // Step 1
  step1.classList.add("active");
  document.getElementById("pipe-step-1-detail").innerText = `Monitoring "${filename}" -> Temp lock verified released.`;

  setTimeout(() => {
    step1.classList.remove("active");
    step1.classList.add("done");
    step2.classList.add("active");

    // Cleaned aliases
    const aliases = [];
    if (/flat/i.test(filename)) aliases.push("flat -> formal languages and automata theory");
    if (/pyq/i.test(filename)) aliases.push("pyq -> previous year question paper");
    if (/ml/i.test(filename)) aliases.push("ml -> machine learning");
    const aliasText = aliases.length ? aliases.join(" • ") : "No alias needed, cleaned standard tokens";
    document.getElementById("pipe-step-2-detail").innerText = `Text extracted (${content.length} chars) • ${aliasText}`;

    setTimeout(() => {
      step2.classList.remove("active");
      step2.classList.add("done");
      step3.classList.add("active");
      document.getElementById("pipe-step-3-detail").innerText = `all-MiniLM-L6-v2 vector computed. Cosine distance matched against 142 folder centroids.`;

      setTimeout(() => {
        step3.classList.remove("active");
        step3.classList.add("done");
        step4.classList.add("active");

        const isRouted = finalScore >= threshold;
        const resultCard = document.getElementById("sim-result-card");
        const statusBadge = document.getElementById("sim-result-status");
        const scoreDisplay = document.getElementById("sim-result-score");
        const destBox = document.getElementById("sim-dest-path");
        const undoBtn = document.getElementById("btn-sim-undo");

        if (isRouted) {
          statusBadge.innerText = "MOVED TO DESTINATION";
          statusBadge.className = "result-status-tag";
          destBox.innerText = `${destFolder}/${filename}`;
          document.getElementById("pipe-step-4-detail").innerText = `Atomic move complete -> Logged to SQLite (ID #${Math.floor(Math.random() * 800 + 100)})`;
          undoBtn.style.display = "inline-flex";
          lastSimulatedFile = { filename, destFolder, score: finalScore };
        } else {
          statusBadge.innerText = "SKIPPED: LOW CONFIDENCE";
          statusBadge.className = "result-status-tag skipped";
          destBox.innerText = `Remains safely in Downloads directory (Score ${finalScore.toFixed(3)} < Threshold ${threshold.toFixed(2)})`;
          document.getElementById("pipe-step-4-detail").innerText = `Safely skipped. Did not touch file to avoid incorrect routing.`;
          undoBtn.style.display = "none";
          lastSimulatedFile = null;
        }

        scoreDisplay.innerText = `Score: ${finalScore.toFixed(3)} (Min: ${threshold.toFixed(2)})`;
        step4.classList.remove("active");
        step4.classList.add("done");
        isSimulating = false;
      }, 300);
    }, 280);
  }, 250);
}

// Simulate Undo
function undoSimulatedMove() {
  if (!lastSimulatedFile) {
    showToast("No active move to undo.", "info");
    return;
  }
  const file = lastSimulatedFile.filename;
  showToast(`↺ Restored "${file}" back to Downloads directory.`, "success");
  document.getElementById("sim-result-status").innerText = "UNDONE -> RESTORED TO DOWNLOADS";
  document.getElementById("sim-result-status").className = "result-status-tag skipped";
  document.getElementById("sim-dest-path").innerText = `Restored to: A:/GATE27/${file}`;
  document.getElementById("btn-sim-undo").style.display = "none";
  lastSimulatedFile = null;
}

// Simulate Correct / Teach command
function promptSimCorrect() {
  const newFolder = prompt("Enter target folder to teach the neural model (e.g. A:/GATE27/FLAT/Assignments):", "A:/GATE27/FLAT/Assignments");
  if (newFolder) {
    showToast(`🧠 Learning registered! Updated centroid cluster for "${newFolder}"`, "success");
    document.getElementById("sim-dest-path").innerText = `${newFolder}/${document.getElementById("sim-filename").value.trim()}`;
    document.getElementById("sim-result-status").innerText = "CORRECTED & RE-WEIGHTED";
  }
}

// Switch Guide Tab
function switchGuideTab(tabId, btn) {
  const tabs = document.querySelectorAll(".guide-tab-content");
  tabs.forEach(t => t.classList.remove("active"));

  const buttons = document.querySelectorAll(".guide-tab-btn");
  buttons.forEach(b => b.classList.remove("active"));

  const targetTab = document.getElementById(tabId);
  if (targetTab) {
    targetTab.classList.add("active");
    btn.classList.add("active");
  }
}

// Interactive Config Builder
function updateConfigSlider(type, val) {
  if (type === "threshold") {
    document.getElementById("cfg-threshold-val").innerText = parseFloat(val).toFixed(2);
  } else if (type === "weight") {
    document.getElementById("cfg-weight-val").innerText = parseFloat(val).toFixed(2);
  }
  generateConfigJson();
}

function generateConfigJson() {
  const downloads = document.getElementById("cfg-downloads").value.trim() || "A:/GATE27";
  const rawRoots = document.getElementById("cfg-roots").value.split("\n").map(r => r.trim()).filter(Boolean);
  const threshold = parseFloat(document.getElementById("cfg-threshold").value);
  const weight = parseFloat(document.getElementById("cfg-weight").value);
  const notifs = document.getElementById("cfg-notifications").checked;
  const dryRun = document.getElementById("cfg-dryrun").checked;

  const cfg = {
    roots: rawRoots.length ? rawRoots : ["A:/GATE27", "~/Documents"],
    downloads_dir: downloads,
    ignore_dirs: [
      "AppData", "Program Files", "node_modules", "venv", ".git", "__pycache__"
    ],
    confidence_threshold: threshold,
    filename_weight: weight,
    aliases: {
      flat: "formal languages and automata theory",
      pyq: "previous year question paper exam",
      ml: "machine learning"
    },
    temp_extensions: [".crdownload", ".part", ".tmp", ".download"],
    poll_interval: 1.0,
    dry_run: dryRun,
    notifications: notifs
  };

  document.getElementById("generated-json").innerText = JSON.stringify(cfg, null, 2);
}

// Hero showcase undo simulation
function simulateUndo(btn) {
  showToast("↺ Reverted GATE_2024_FLAT_Solutions_final.pdf back to Downloads folder", "success");
  btn.innerText = "Restored!";
  btn.disabled = true;
  btn.style.opacity = "0.5";
}

// Copy to clipboard helper
function copySnippet(text, buttonElementOrId) {
  let btn = typeof buttonElementOrId === "string" ? document.getElementById(buttonElementOrId) : buttonElementOrId;
  const originalHtml = btn ? btn.innerHTML : null;

  navigator.clipboard.writeText(text).then(() => {
    showToast("Copied to clipboard!", "success");
    if (btn) {
      btn.innerHTML = `<span style="color:#34d399">✓ Copied</span>`;
      setTimeout(() => {
        if (originalHtml) btn.innerHTML = originalHtml;
      }, 2000);
    }
  }).catch(() => {
    showToast("Please copy manually from the box.", "info");
  });
}

// Toast notification helper
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const toast = document.createElement("div");
  toast.className = "toast";
  toast.innerHTML = `
    <span>${type === "success" ? "✅" : "ℹ️"}</span>
    <span>${message}</span>
  `;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateX(100%)";
    toast.style.transition = "0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

// Check if Python launcher daemon backend is reachable
function checkBackendStatus() {
  fetch("/api/status")
    .then(res => res.json())
    .then(data => {
      const badge = document.getElementById("daemon-badge-text");
      if (badge && data.status) {
        badge.innerText = `Daemon Live (${data.indexed_folders || 142} folders indexed)`;
      }
    })
    .catch(() => {
      // Standalone mode is fine
    });
}
