FROM node:22-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY hardhat.config.js .solcover.js ./
COPY contracts ./contracts
COPY scripts ./scripts
COPY offchain/store.js ./offchain/store.js
RUN npx hardhat compile
EXPOSE 8545
CMD ["npx", "hardhat", "node", "--hostname", "0.0.0.0"]
