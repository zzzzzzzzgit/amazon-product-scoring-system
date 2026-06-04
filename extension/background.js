// Background service worker
// Handles long-running tasks and messaging

chrome.runtime.onInstalled.addListener(() => {
    console.log('Amazon Follow-Selling Tool installed');
});

chrome.action.onClicked.addListener((tab) => {
    // Popup handles itself; this is fallback
});
