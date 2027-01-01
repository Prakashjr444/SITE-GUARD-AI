document.addEventListener("pointerdown", function(event) {
  const button = event.target.closest("button, a, [role='button']");
  if (!button) return;

  const burst = document.createElement("div");
  burst.className = "sg-spark-burst";
  burst.style.left = event.clientX + "px";
  burst.style.top = event.clientY + "px";

  const colors = ["#ffd700", "#ffae00", "#00eaff", "#a855f7", "#ffffff"];

  for (let i = 0; i < 36; i++) {
    const particle = document.createElement("i");
    const angle = Math.PI * 2 * i / 36;
    const distance = 45 + Math.random() * 100;

    particle.className = "sg-spark";
    particle.style.setProperty("--dx", Math.cos(angle) * distance + "px");
    particle.style.setProperty("--dy", Math.sin(angle) * distance + "px");
    particle.style.setProperty("--color", colors[i % colors.length]);

    burst.appendChild(particle);
  }

  document.body.appendChild(burst);
  setTimeout(() => burst.remove(), 1200);
});

console.log("SITE GUARD AI SPARK EFFECT LOADED");
