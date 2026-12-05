import {defineConfig,devices} from "@playwright/test";
export default defineConfig({
  testDir:"./e2e",testMatch:"real-api.spec.ts",
  workers:1,timeout:120000,
  use:{
    baseURL:"http://127.0.0.1:4173",trace:"retain-on-failure",
    video:{mode:"on",size:{width:1600,height:1000}},
    launchOptions:{slowMo:1100},
  },
  webServer:{command:"npm run preview -- --host 127.0.0.1 --port 4173",url:"http://127.0.0.1:4173",reuseExistingServer:false},
  projects:[{name:"desktop-demo",use:{...devices["Desktop Chrome"],viewport:{width:1600,height:1000}}}]
});
