// Trading and investing quotes shown on the home and sign-in pages. Edit freely.
// Only quotes with a well-documented source are attributed to a person; sayings are marked "Trading proverb".
window.QUOTES = [
  ["Rule No. 1: Never lose money. Rule No. 2: Never forget rule No. 1.", "Warren Buffett"],
  ["Be fearful when others are greedy and greedy when others are fearful.", "Warren Buffett"],
  ["Risk comes from not knowing what you're doing.", "Warren Buffett"],
  ["The investor's chief problem, and even his worst enemy, is likely to be himself.", "Benjamin Graham"],
  ["The four most dangerous words in investing are: 'This time it's different.'", "Sir John Templeton"],
  ["Know what you own, and know why you own it.", "Peter Lynch"],
  ["It's not whether you're right or wrong that's important, but how much money you make when you're right and how much you lose when you're wrong.", "George Soros"],
  ["The elements of good trading are: cutting losses, cutting losses, and cutting losses.", "Ed Seykota"],
  ["Losers average losers.", "Paul Tudor Jones"],
  ["It never was my thinking that made the big money for me. It always was my sitting.", "Reminiscences of a Stock Operator"],
  ["There is nothing new in Wall Street. There can't be, because speculation is as old as the hills.", "Reminiscences of a Stock Operator"],
  ["Plan your trade and trade your plan.", "Trading proverb"],
  ["The trend is your friend.", "Trading proverb"],
  ["Cut your losses short and let your profits run.", "Trading proverb"],
];

// Show a random quote in `el`; with rotateMs, move to the next one on a timer and on click.
window.showQuotes = function (el, rotateMs) {
  if (!el || !window.QUOTES.length) return;
  let i = Math.floor(Math.random() * QUOTES.length);
  const paint = () => {
    const [q, who] = QUOTES[i % QUOTES.length];
    el.classList.remove("in");
    setTimeout(() => {
      el.querySelector("blockquote").textContent = `“${q}”`;
      el.querySelector("figcaption").textContent = `— ${who}`;
      el.classList.add("in");
    }, 180);
  };
  paint();
  if (rotateMs) {
    let timer = setInterval(() => { i++; paint(); }, rotateMs);
    el.addEventListener("click", () => { clearInterval(timer); i++; paint(); timer = setInterval(() => { i++; paint(); }, rotateMs); });
    el.title = "Click for another quote";
  }
};
