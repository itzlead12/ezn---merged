/**
 * EZN landing — light interactions only.
 */
(function () {
  const header = document.getElementById("site-header");
  const menuToggle = document.getElementById("menu-toggle");
  const sidebar = document.getElementById("sidebar");
  const overlay = document.getElementById("sidebar-overlay");
  const sidebarClose = document.getElementById("sidebar-close");
  const demoModal = document.getElementById("demo-modal");

  function setSidebar(open) {
    if (!sidebar || !overlay || !menuToggle) return;
    sidebar.classList.toggle("is-open", open);
    overlay.classList.toggle("is-open", open);
    overlay.hidden = !open;
    menuToggle.setAttribute("aria-expanded", open ? "true" : "false");
    document.body.style.overflow = open ? "hidden" : "";
  }

  if (menuToggle) {
    menuToggle.addEventListener("click", function () {
      setSidebar(!sidebar.classList.contains("is-open"));
    });
  }
  if (sidebarClose) sidebarClose.addEventListener("click", function () { setSidebar(false); });
  if (overlay) overlay.addEventListener("click", function () { setSidebar(false); });

  if (sidebar) {
    sidebar.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", function () { setSidebar(false); });
    });
  }

  window.addEventListener(
    "scroll",
    function () {
      if (!header) return;
      header.classList.toggle("is-scrolled", window.scrollY > 12);
    },
    { passive: true }
  );

  // Reveal on scroll
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-in");
            io.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -40px 0px" }
    );
    reveals.forEach(function (el) { io.observe(el); });
  } else {
    reveals.forEach(function (el) { el.classList.add("is-in"); });
  }

  // Soft parallax on hero showcase
  const parallax = document.querySelector("[data-parallax]");
  if (parallax && window.matchMedia("(pointer:fine)").matches) {
    parallax.addEventListener("mousemove", function (e) {
      const rect = parallax.getBoundingClientRect();
      const x = (e.clientX - rect.left) / rect.width - 0.5;
      const y = (e.clientY - rect.top) / rect.height - 0.5;
      parallax.style.transform = "translate(" + x * 10 + "px," + y * 8 + "px)";
    });
    parallax.addEventListener("mouseleave", function () {
      parallax.style.transform = "";
    });
  }

  // FAQ accordion
  document.querySelectorAll(".faq-item").forEach(function (item) {
    const btn = item.querySelector("button");
    const panel = item.querySelector(".faq-panel");
    if (!btn || !panel) return;
    btn.addEventListener("click", function () {
      const open = item.classList.contains("is-open");
      document.querySelectorAll(".faq-item").forEach(function (other) {
        other.classList.remove("is-open");
        const ob = other.querySelector("button");
        const op = other.querySelector(".faq-panel");
        if (ob) ob.setAttribute("aria-expanded", "false");
        if (op) op.style.maxHeight = null;
      });
      if (!open) {
        item.classList.add("is-open");
        btn.setAttribute("aria-expanded", "true");
        panel.style.maxHeight = panel.scrollHeight + "px";
      }
    });
  });

  // Demo modal
  function openDemo() {
    if (!demoModal) return;
    demoModal.hidden = false;
    demoModal.classList.add("is-open");
  }
  function closeDemo() {
    if (!demoModal) return;
    demoModal.hidden = true;
    demoModal.classList.remove("is-open");
  }
  document.querySelectorAll("[data-demo-trigger]").forEach(function (el) {
    el.addEventListener("click", openDemo);
  });
  document.querySelectorAll("[data-demo-close]").forEach(function (el) {
    el.addEventListener("click", closeDemo);
  });
  if (demoModal) {
    demoModal.addEventListener("click", function (e) {
      if (e.target === demoModal) closeDemo();
    });
  }

  // Team tilt cards
  const tiltCards = document.querySelectorAll(".tilt-card");
  const finePointer = window.matchMedia("(pointer:fine)").matches;
  if (finePointer) {
    tiltCards.forEach(function (card) {
      card.addEventListener("mousemove", function (e) {
        const rect = card.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const rotateX = (rect.height / 2 - y) / 18;
        const rotateY = (x - rect.width / 2) / 18;
        card.style.transform =
          "rotateX(" + rotateX + "deg) rotateY(" + rotateY + "deg) scale3d(1.02,1.02,1.02)";
      });
      card.addEventListener("mouseleave", function () {
        card.style.transform = "rotateX(0deg) rotateY(0deg) scale3d(1,1,1)";
      });
    });
  }

  // Bottom nav active state
  const bottomLinks = document.querySelectorAll("[data-bottom-nav]");
  const sections = ["top", "features", "business"].map(function (id) {
    return document.getElementById(id);
  }).filter(Boolean);

  function updateBottomNav() {
    if (!bottomLinks.length) return;
    let active = "top";
    const y = window.scrollY + 120;
    sections.forEach(function (sec) {
      if (sec.offsetTop <= y) active = sec.id;
    });
    bottomLinks.forEach(function (link) {
      const href = link.getAttribute("href") || "";
      link.classList.toggle("is-active", href === "#" + active);
    });
  }
  window.addEventListener("scroll", updateBottomNav, { passive: true });
  updateBottomNav();
})();
